#!/usr/bin/env python3
"""공개 코퍼스 실측 — GitHub 코드 검색으로 실제 sshd_config · ssh_config · authorized_keys 를 받아 잰다.

    python3 tools/corpus_probe.py          # work/corpus-report.json

파일은 저장소에 넣지 않는다 (개수·규칙 적중·시간만 남긴다). gh CLI 로 검색하고 blob 만 받는다.
"""

from __future__ import annotations

import json
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ssh_guard import audit, bundle as B, report, rules  # noqa: E402

CTX = {"user": "admin", "host": "web1.example.com", "addr": "203.0.113.10", "lport": 22,
       "alias": "web1", "now": "2026-12-23T00:00:00Z"}
SSHD_CTX = {"host": "web1.example.com", "addr": "203.0.113.10", "lport": 22,
            "now": "2026-12-23T00:00:00Z"}  # user 를 모르는 상태 — Match User 는 평가하지 않는다


def gh(args: list[str]) -> str:
    result = subprocess.run(["gh", *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip()[:200])
    return result.stdout


def search(query: str, per_page: int = 60) -> list[dict]:
    raw = gh(["api", f"search/code?q={query}&per_page={per_page}"])
    return json.loads(raw).get("items", [])


def blob(full_name: str, sha: str) -> str | None:
    try:
        return gh(["api", f"repos/{full_name}/git/blobs/{sha}",
                   "-H", "Accept: application/vnd.github.raw"])
    except RuntimeError:
        return None


def looks_sshd(text: str) -> bool:
    """진짜 sshd_config(man 페이지·템플릿·스크립트가 아닌 것): 아는 지시어가 절반 이상."""
    import re
    from ssh_guard import sshd as sshd_mod
    if text.lstrip().startswith("#!") or ".\\\"" in text or ".TH " in text:
        return False
    known = other = 0
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "{{" in stripped or "<%" in stripped or "${" in stripped or "}}" in stripped:
            return False
        match = re.match(r"^([A-Za-z][A-Za-z0-9]*)(?:\s*=\s*|\s+)(.+)$", stripped)
        if match and match.group(1).lower() in sshd_mod.KNOWN_SSHD_KEYWORDS:
            known += 1
        elif match and match.group(1).lower() in sshd_mod.DEPRECATED_ALIASES:
            known += 1
        else:
            other += 1
    return known >= 3 and known >= other


def looks_client(text: str) -> bool:
    import re
    from ssh_guard import sshconfig as client_mod
    if text.lstrip().startswith("#!") or ".\\\"" in text or ".TH " in text:
        return False
    known = other = hosts = 0
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "{{" in stripped or "<%" in stripped:
            return False
        match = re.match(r"^([A-Za-z][A-Za-z0-9]*)(?:\s*=\s*|\s+)(.+)$", stripped)
        if not match:
            other += 1
            continue
        key = match.group(1).lower()
        if key == "host":
            hosts += 1
        if key in client_mod.KNOWN_CLIENT_KEYWORDS:
            known += 1
        else:
            other += 1
    return hosts >= 1 and known >= 3 and known >= other


def looks_ak(text: str) -> bool:
    from ssh_guard import keys as keys_mod
    parsed = keys_mod.parse_authorized_keys_text(text)
    return len(parsed.entries) >= 1 and len(parsed.issues) <= len(parsed.entries)


def collect(kind: str, queries: list[str], want: int, filter_fn) -> list[tuple[str, str, str]]:
    import hashlib
    seen: set[str] = set()
    content_seen: set[str] = set()
    out: list[tuple[str, str, str]] = []
    for query in queries:
        if len(out) >= want:
            break
        try:
            items = search(query)
        except RuntimeError as exc:
            print(f"  search 실패 {query}: {exc}")
            continue
        time.sleep(1.0)
        for item in items:
            if len(out) >= want:
                break
            repo = item["repository"]["full_name"]
            path = item["path"]
            sha = item["sha"]
            key = f"{repo}:{path}"
            if key in seen:
                continue
            seen.add(key)
            text = blob(repo, sha)
            if text is None or len(text) < 20 or len(text) > 200_000:
                continue
            if not filter_fn(text):
                continue
            digest = hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()
            if digest in content_seen:
                continue
            content_seen.add(digest)
            out.append((repo, path, text))
    return out


def top_rules(results: list[audit.AuditResult], limit: int = 15) -> list[dict]:
    counts: dict[str, int] = {}
    for result in results:
        for rule_id in result.rules_hit:
            counts[rule_id] = counts.get(rule_id, 0) + 1
    ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]
    return [{"rule": rule, "files": n, "severity": rules.RULES[rule].severity} for rule, n in ordered]


def verdicts(results: list[audit.AuditResult]) -> dict[str, int]:
    out = {"pass": 0, "warn": 0, "hold": 0}
    for result in results:
        out[result.verdict] += 1
    return out


def main() -> int:
    started = time.perf_counter()
    report_data: dict = {"ctx": CTX, "collected_at": "2026-12-23 KST"}

    # ---------------------------------------------------------- sshd_config
    print("sshd_config 수집…")
    sshd_files = collect("sshd", ["filename:sshd_config", "filename:sshd_config+PermitRootLogin"], 45, looks_sshd)
    sshd_results = []
    sshd_times = []
    sshd_entries = 0
    sshd_issues = 0
    issue_codes: dict[str, int] = {}
    from ssh_guard import sshd as sshd_mod
    for repo, path, text in sshd_files:
        t0 = time.perf_counter()
        doc = sshd_mod.parse_sshd_text(text, name=f"{repo}:{path}")
        bundle = B.Bundle()
        bundle.ctx = dict(SSHD_CTX)
        bundle.sshd = doc
        result = audit.audit_bundle(bundle)
        sshd_times.append((time.perf_counter() - t0) * 1000)
        sshd_entries += len(doc.entries)
        sshd_issues += len(doc.issues)
        for issue in doc.issues:
            issue_codes[issue.code] = issue_codes.get(issue.code, 0) + 1
        sshd_results.append(result)
    scores = [r.score for r in sshd_results] or [0]
    data: dict = {
        "files": len(sshd_files),
        "entries": sshd_entries,
        "parse_issues": sshd_issues,
        "parse_issue_codes": issue_codes,
        "verdicts": verdicts(sshd_results),
        "score_median": statistics.median(scores),
        "score_max": max(scores),
        "ms_per_file_median": round(statistics.median(sshd_times), 2) if sshd_times else 0,
        "rules_hit_files": sum(len(r.rules_hit) for r in sshd_results),
        "avg_rules_per_file": round(sum(len(r.rules_hit) for r in sshd_results) / max(1, len(sshd_results)), 1),
        "top_rules": top_rules(sshd_results, 20),
    }
    report_data["sshd_config"] = data
    print(f"  {len(sshd_files)}개 · 판정 {data['verdicts']} · 점수 중앙 {data['score_median']}")

    # ---------------------------------------------------------- ssh_config
    print("ssh_config 수집…")
    client_files = collect("client", ["filename:ssh_config"], 35, looks_client)
    client_results = []
    client_times = []
    from ssh_guard import sshconfig as client_mod
    alias_found = 0
    for repo, path, text in client_files:
        t0 = time.perf_counter()
        doc = client_mod.parse_client_text(text, name=f"{repo}:{path}")
        alias = "web1"
        for block in doc.host_blocks:
            concrete = [p for p in block.patterns if not p.startswith("!") and "*" not in p and "?" not in p]
            if concrete:
                alias = concrete[0]
                break
        bundle = B.Bundle()
        bundle.ctx = {**CTX, "alias": alias, "host": alias}
        bundle.ssh_config = doc
        result = audit.audit_bundle(bundle)
        eff = client_mod.effective_client(doc, alias, B.client_context(bundle.ctx))
        alias_found += int(eff.alias_found)
        client_times.append((time.perf_counter() - t0) * 1000)
        client_results.append(result)
    data = {
        "files": len(client_files),
        "alias_found": alias_found,
        "verdicts": verdicts(client_results),
        "score_median": statistics.median([r.score for r in client_results] or [0]),
        "ms_per_file_median": round(statistics.median(client_times), 2) if client_times else 0,
        "top_rules": top_rules(client_results, 20),
    }
    report_data["ssh_config"] = data
    print(f"  {len(client_files)}개 · 판정 {data['verdicts']}")

    # ---------------------------------------------------------- authorized_keys
    print("authorized_keys 수집…")
    ak_files = collect("ak", ["filename:authorized_keys"], 35, looks_ak)
    ak_results = []
    from ssh_guard import keys as keys_mod
    total_keys = 0
    optioned = 0
    restricted = 0
    for repo, path, text in ak_files:
        parse = keys_mod.parse_authorized_keys_text(text)
        total_keys += len(parse.entries)
        for entry in parse.entries:
            if entry.options:
                optioned += 1
            if entry.restricted:
                restricted += 1
        bundle = B.Bundle()
        bundle.ctx = dict(CTX)
        B.load_authorized_keys_text(bundle, text, name=f"{repo}:{path}")
        ak_results.append(audit.audit_bundle(bundle))
    data = {
        "files": len(ak_files),
        "keys": total_keys,
        "keys_with_options": optioned,
        "keys_restricted": restricted,
        "verdicts": verdicts(ak_results),
        "top_rules": top_rules(ak_results, 20),
    }
    report_data["authorized_keys"] = data
    print(f"  {len(ak_files)}개 · 키 {total_keys} · 옵션 있음 {optioned}")

    report_data["elapsed_s"] = round(time.perf_counter() - started, 1)
    out = ROOT / "work" / "corpus-report.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report_data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report_data, ensure_ascii=False, indent=1)[:4000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
