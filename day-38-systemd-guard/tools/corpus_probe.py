#!/usr/bin/env python3
"""공개 코퍼스 실측 — GitHub 코드 검색으로 실제 .service 유닛을 받아 잰다.

    python3 tools/corpus_probe.py            # work/corpus-report.json

파일은 저장소에 넣지 않는다 (개수·규칙 적중·시간만 남긴다). gh CLI 로 검색하고 blob 만 받는다.
systemd/systemd 공식 units 도 함께 잰다.
"""

from __future__ import annotations

import json
import statistics
import subprocess
import sys
import time
import urllib.parse
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from systemd_guard import audit, bundle as B, rules  # noqa: E402

QUERIES = [
    '"ExecStart=" extension:service',
    '"User=" extension:service',
    '"Restart=on-failure" extension:service',
    '"WantedBy=multi-user.target" extension:service',
    '"NoNewPrivileges=true" extension:service',
    '"PrivateTmp=true" extension:service',
]

TARGET_SAMPLE = 60


def gh(args: list[str]) -> str:
    result = subprocess.run(["gh", *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip()[:240])
    return result.stdout


def search(query: str, per_page: int = 50) -> list[dict]:
    encoded = urllib.parse.quote(query, safe="")
    raw = gh(["api", f"search/code?q={encoded}&per_page={per_page}"])
    return json.loads(raw).get("items", [])


def blob(full_name: str, sha: str) -> str | None:
    try:
        return gh(["api", f"repos/{full_name}/git/blobs/{sha}",
                   "-H", "Accept: application/vnd.github.raw"])
    except RuntimeError:
        return None


def looks_unit(text: str) -> bool:
    """진짜 unit 파일 (스크립트·템플릿·문서가 아닌 것)."""
    if not text or text.lstrip().startswith("#!"):
        return False
    if any(marker in text[:4000] for marker in ("{{", "{%", "<%", ".TH ")):
        return False
    if "[Service]" not in text and "[Unit]" not in text:
        return False
    known = other = 0
    in_section = False
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith(("#", ";")):
            continue
        if s.startswith("["):
            in_section = True
            continue
        if "=" not in s:
            other += 1
            continue
        key = s.split("=", 1)[0].strip()
        if key in rules_known_keys():
            known += 1
        else:
            other += 1
    return in_section and known >= 3 and known >= other


_KEYS_CACHE: frozenset[str] | None = None


def rules_known_keys() -> frozenset[str]:
    global _KEYS_CACHE
    if _KEYS_CACHE is None:
        from systemd_guard.catalog import SECTION_KEYS
        _KEYS_CACHE = frozenset().union(*SECTION_KEYS.values())
    return _KEYS_CACHE


def probe_one(name: str, text: str) -> dict:
    b = B.Bundle()
    B.load_unit_text(b, text, name=name, source=name)
    t0 = time.perf_counter()
    result = audit.audit_bundle(b)
    elapsed = (time.perf_counter() - t0) * 1000
    eff = b.effective()
    area_counts: Counter = Counter()
    issue_list: list[dict] = []
    for f in result.findings:
        area_counts[rules.RULES[f.rule].area] += 1
    for issue in b.all_issues():
        issue_list.append({"rule": issue.rule, "detail": issue.detail, "line": issue.lineno})
    return {
        "name": name,
        "score": result.score,
        "verdict": result.verdict,
        "counts": result.counts,
        "rules": sorted(result.rules_hit),
        "area_counts": dict(area_counts),
        "parse_issue_list": issue_list,
        "findings_n": len(result.findings),
        "ms": round(elapsed, 3),
        "directives": b.main.directive_count if b.main else 0,
        "parse_issues": len(b.all_issues()),
        "user": eff.get("User"),
        "hardening": sum(1 for k in ("NoNewPrivileges", "ProtectSystem", "PrivateTmp",
                                      "PrivateDevices", "ProtectHome")
                         if (eff.get(k) or "").lower() in ("yes", "true", "strict", "full", "1", "disconnected")),
    }


def summarize(label: str, items: list[dict]) -> dict:
    if not items:
        return {"label": label, "files": 0}
    rulec: Counter = Counter()
    issuec: Counter = Counter()
    verdicts: Counter = Counter()
    areac: Counter = Counter()
    issue_samples: list[dict] = []
    scores: list[int] = []
    for it in items:
        verdicts[it["verdict"]] += 1
        scores.append(it["score"])
        for r in it["rules"]:
            rulec[r] += 1
        for area, n in it["area_counts"].items():
            areac[area] += n
        for issue in it["parse_issue_list"]:
            issuec[issue["rule"]] += 1
            if len(issue_samples) < 24:
                issue_samples.append({"file": it["name"], **issue})
    total_ms = sum(it["ms"] for it in items)
    return {
        "label": label,
        "files": len(items),
        "directives": sum(it["directives"] for it in items),
        "verdicts": dict(verdicts),
        "score_median": statistics.median(scores),
        "score_max": max(scores),
        "score_mean": round(statistics.mean(scores), 1),
        "ms_per_file_median": round(statistics.median(it["ms"] for it in items), 3),
        "total_ms": round(total_ms, 1),
        "parse_issues": sum(it["parse_issues"] for it in items),
        "files_with_parse_issue": sum(1 for it in items if it["parse_issues"]),
        "parse_issue_kinds": dict(issuec),
        "parse_issue_samples": issue_samples,
        "area_findings": dict(areac),
        "with_user": sum(1 for it in items if it["user"]),
        "hardening_avg": round(statistics.mean(it["hardening"] for it in items), 2),
        "top_rules": rulec.most_common(15),
        "never_hit": sorted(set(rules.RULES) - set(rulec)),
    }


def fetch_systemd_official() -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    items = json.loads(gh(["api", "repos/systemd/systemd/contents/units"]))
    for item in items:
        if item["name"].endswith(".service") and item.get("type") == "file":
            text = blob("systemd/systemd", item["sha"])
            if text is not None:
                out.append((item["name"], text))
    return out


def fetch_samples() -> list[tuple[str, str]]:
    seen: set[tuple[str, str]] = set()
    collected: list[tuple[str, str]] = []
    for query in QUERIES:
        try:
            items = search(query, per_page=50)
        except RuntimeError as exc:
            print(f"  검색 실패 {query}: {exc}", file=sys.stderr)
            continue
        for item in items:
            full = item["repository"]["full_name"]
            path = item["path"]
            if not path.endswith(".service"):
                continue
            key = (full, path)
            if key in seen:
                continue
            seen.add(key)
            if len(collected) >= TARGET_SAMPLE:
                break
            text = blob(full, item["sha"])
            if text is None or not looks_unit(text):
                continue
            collected.append((f"{full}:{path}", text))
            if len(collected) >= TARGET_SAMPLE:
                break
        if len(collected) >= TARGET_SAMPLE:
            break
    return collected


def main() -> int:
    report: dict = {"date": "2026-12-24 KST", "target": "systemd .service unit files"}

    print("systemd/systemd 공식 units …")
    official = [(name, text) for name, text in fetch_systemd_official()]
    official_items = [probe_one(name, text) for name, text in official if looks_unit(text)]
    report["systemd_official"] = summarize("systemd/systemd units (공식)", official_items)
    print(f"  {len(official_items)}개")

    print("GitHub 코드 검색 표본 …")
    samples = fetch_samples()
    sample_items = [probe_one(name, text) for name, text in samples]
    report["github_samples"] = summarize("GitHub 코드 검색 표본", sample_items)
    if report["github_samples"].get("top_rules"):
        report["github_samples"]["top_rules_detail"] = [
            {"rule": r, "count": c, "title": rules.RULES[r].title, "severity": rules.RULES[r].severity}
            for r, c in report["github_samples"]["top_rules"]
        ]
    print(f"  {len(sample_items)}개")

    out_dir = ROOT / "work"
    out_dir.mkdir(exist_ok=True)
    (out_dir / "corpus-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    for key in ("systemd_official", "github_samples"):
        s = report[key]
        if not s.get("files"):
            print(f"\n[{s['label']}] 0개")
            continue
        print(f"\n[{s['label']}] {s['files']}개 · 지시어 {s['directives']} · 판정 {s['verdicts']}")
        print(f"  점수 중앙 {s['score_median']} · 최고 {s['score_max']} · 평균 {s['score_mean']} · "
              f"{s['ms_per_file_median']}ms/파일 · 파싱 문제 {s['parse_issues']}건({s['files_with_parse_issue']}파일)")
        print(f"  User= 있음 {s['with_user']}/{s['files']} · 하드닝 5종 평균 {s['hardening_avg']}개")
        for rule, count in s["top_rules"][:10]:
            print(f"    {count:4d}  {rule}  ({rules.RULES[rule].severity})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
