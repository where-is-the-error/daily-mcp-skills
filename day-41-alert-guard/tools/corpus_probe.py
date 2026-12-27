#!/usr/bin/env python3
"""공개 Prometheus 규칙 파일·Alertmanager 설정 표본을 모아 alert-guard 로 잰다.

    python tools/corpus_probe.py --save /tmp/alert-guard-corpus --report work/corpus-report.json

GitHub 코드 검색(`gh search code`)으로 공개 파일을 찾아 내려받고, **저장소에 넣지 않은 채** 분석만 한다
(`--save` 폴더는 저장소 밖이나 .gitignore 안에 두세요). 표본은 템플릿(.j2/.tmpl/.gotmpl)이 아닌
`.yml`/`.yaml` 파일만, 400KB 이하만 쓴다.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from alert_guard import audit as A  # noqa: E402
from alert_guard import model as M  # noqa: E402
from alert_guard.rule_defs import BLOCK, HOLD, NOTE, WARN  # noqa: E402

RULE_QUERIES = [
    ("rules.yml", "expr:"), ("alerts.yml", "alert:"), ("alerting_rules.yml", "alert:"),
    ("prometheus-rules.yaml", "alert:"), ("prometheusrule.yaml", "alert:"),
    ("recording_rules.yml", "record:"), ("rules.yaml", "expr:"),
]
AM_QUERIES = [
    ("alertmanager.yml", "receivers:"), ("alertmanager.yaml", "inhibit_rules:"),
    ("alertmanager.yml", "route:"), ("alertmanager.yaml", "receivers:"),
]
SKIP_PARTS = ("template", ".j2", ".tpl", ".tmpl", ".gotmpl", ".erb", ".example", ".old", ".disabled",
              ".md", ".in", ".template")


def _ok_path(path: str) -> bool:
    lower = path.lower()
    if not (lower.endswith(".yml") or lower.endswith(".yaml")):
        return False
    return not any(part in lower for part in SKIP_PARTS)


def gh_search(filename: str, query: str, limit: int = 30) -> list[dict]:
    cmd = ["gh", "search", "code", query, "--filename", filename, "--limit", str(limit),
           "--json", "repository,path"]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    except (OSError, subprocess.TimeoutExpired):
        return []
    if out.returncode != 0:
        return []
    try:
        return json.loads(out.stdout or "[]")
    except json.JSONDecodeError:
        return []


def collect(queries: list[tuple[str, str]], max_files: int) -> list[dict]:
    seen: dict[tuple[str, str], dict] = {}
    for filename, query in queries:
        for item in gh_search(filename, query):
            repo = item["repository"]["nameWithOwner"]
            path = item["path"]
            if not _ok_path(path):
                continue
            seen.setdefault((repo, path), {"repo": repo, "path": path})
        time.sleep(1.0)
    return [seen[k] for k in sorted(seen)][:max_files]


def download(entries: list[dict], folder: Path, max_bytes: int = 400_000) -> list[dict]:
    folder.mkdir(parents=True, exist_ok=True)
    got: list[dict] = []
    for entry in entries:
        repo, path = entry["repo"], entry["path"]
        url = f"https://raw.githubusercontent.com/{repo}/HEAD/{urllib.parse.quote(path)}"
        safe = (repo.replace("/", "__") + "__" + path.replace("/", "_"))[-170:]
        target = folder / safe
        if not target.exists():
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "alert-guard-corpus-probe"})
                data = urllib.request.urlopen(req, timeout=25).read()
            except Exception as exc:  # noqa: BLE001
                print(f"  건너뜀 {repo}/{path}: {exc}", file=sys.stderr)
                continue
            if len(data) > max_bytes or b"\x00" in data[:512]:
                continue
            target.write_bytes(data)
        got.append({**entry, "file": target.name, "url": url, "bytes": target.stat().st_size})
    return got


def audit_rules_file(path: Path) -> tuple[A.AuditResult, dict, float]:
    bundle = M.Bundle()
    M.set_policy(bundle, scrape_interval="15s", evaluation_interval="1m")
    M.add_rules_file(bundle, path)
    t0 = time.perf_counter()
    result = A.audit_bundle(bundle)
    elapsed = (time.perf_counter() - t0) * 1000
    f = bundle.rule_files[0]
    groups = f.groups
    rules = [r for g in groups for r in g.rules]
    info = {
        "groups": len(groups),
        "rules": len(rules),
        "alerts": sum(1 for r in rules if r.kind == "alert"),
        "records": sum(1 for r in rules if r.kind == "record"),
        "exprs": sum(1 for r in rules if r.expr_text is not None),
        "expr_errors": sum(1 for r in rules if r.expr_error is not None),
        "yaml_ok": f.yaml.ok,
    }
    return result, info, elapsed


def audit_am_file(path: Path) -> tuple[A.AuditResult, dict, float]:
    bundle = M.Bundle()
    M.set_policy(bundle, scrape_interval="15s", evaluation_interval="1m")
    M.set_policy(bundle, now=1798243200.0)   # 2026-12-26T00:00:00Z
    M.add_alertmanager_file(bundle, path)
    t0 = time.perf_counter()
    result = A.audit_bundle(bundle)
    elapsed = (time.perf_counter() - t0) * 1000
    cfg = bundle.alertmanager
    routes = sum(1 for _ in cfg.route.walk()) if cfg and cfg.route else 0
    info = {
        "yaml_ok": cfg.yaml.ok if cfg else False,
        "routes": routes,
        "receivers": len(cfg.receivers) if cfg else 0,
        "inhibit_rules": len(cfg.inhibit_rules) if cfg else 0,
        "time_intervals": len(cfg.time_intervals) if cfg else 0,
    }
    return result, info, elapsed


def summarize_rule_results(results: list[dict]) -> dict:
    verdicts = {"pass": 0, "warn": 0, "hold": 0}
    severity = {BLOCK: 0, WARN: 0, NOTE: 0, HOLD: 0}
    rule_counts: dict[str, int] = {}
    area_counts: dict[str, int] = {}
    for item in results:
        verdicts[item["verdict"]] += 1
        for f in item["findings"]:
            severity[f["severity"]] += 1
            rule_counts[f["rule"]] = rule_counts.get(f["rule"], 0) + 1
            area = f["rule"].split("-")[0]
            area_counts[area] = area_counts.get(area, 0) + 1
    top = sorted(rule_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return {"verdicts": verdicts, "severity_totals": severity,
            "distinct_rules_hit": len(rule_counts), "top_rules": top[:30], "area_totals": area_counts}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--save", default="/tmp/alert-guard-corpus", help="내려받은 표본을 둘 폴더 (저장소 밖)")
    parser.add_argument("--report", default=str(ROOT / "work" / "corpus-report.json"))
    parser.add_argument("--max-rules", type=int, default=70)
    parser.add_argument("--max-am", type=int, default=36)
    parser.add_argument("--offline", action="store_true", help="검색·다운로드 없이 --save 폴더의 파일만 다시 잰다")
    args = parser.parse_args(argv)

    save = Path(args.save)
    manifest_path = save / "manifest.json"
    if args.offline and manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    else:
        print("공개 규칙 파일 검색…", file=sys.stderr)
        rule_entries = collect(RULE_QUERIES, args.max_rules)
        print(f"  후보 {len(rule_entries)}개 내려받기…", file=sys.stderr)
        got_rules = download(rule_entries, save / "rules")
        print("공개 Alertmanager 설정 검색…", file=sys.stderr)
        am_entries = collect(AM_QUERIES, args.max_am)
        print(f"  후보 {len(am_entries)}개 내려받기…", file=sys.stderr)
        got_am = download(am_entries, save / "am")
        manifest = {"rules": got_rules, "alertmanager": got_am}
        save.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    # 규칙 파일
    rule_results: list[dict] = []
    totals = {"groups": 0, "rules": 0, "alerts": 0, "records": 0, "exprs": 0, "expr_errors": 0}
    times: list[float] = []
    for entry in manifest.get("rules", []):
        path = save / "rules" / entry["file"]
        if not path.exists():
            continue
        result, info, elapsed = audit_rules_file(path)
        times.append(elapsed)
        for key in totals:
            totals[key] += info[key]
        rule_results.append({"repo": entry["repo"], "path": entry["path"], "url": entry["url"], "bytes": entry["bytes"],
                             **info, "score": result.score, "verdict": result.verdict, "counts": result.counts,
                             "ms": round(elapsed, 2), "findings": [f.as_dict() for f in result.findings]})
    rule_summary = {
        "files": len(rule_results),
        "bytes": sum(r["bytes"] for r in rule_results),
        **totals,
        "median_ms": round(sorted(times)[len(times) // 2], 2) if times else 0,
        "ms_per_file": round(sum(times) / len(times), 2) if times else 0,
        **summarize_rule_results(rule_results),
    }
    # Alertmanager 설정
    am_results: list[dict] = []
    am_times: list[float] = []
    for entry in manifest.get("alertmanager", []):
        path = save / "am" / entry["file"]
        if not path.exists():
            continue
        result, info, elapsed = audit_am_file(path)
        am_times.append(elapsed)
        am_results.append({"repo": entry["repo"], "path": entry["path"], "url": entry["url"], "bytes": entry["bytes"],
                           **info, "score": result.score, "verdict": result.verdict, "counts": result.counts,
                           "ms": round(elapsed, 2), "findings": [f.as_dict() for f in result.findings]})
    am_summary = {
        "files": len(am_results),
        "routes": sum(r["routes"] for r in am_results),
        "receivers": sum(r["receivers"] for r in am_results),
        "inhibit_rules": sum(r["inhibit_rules"] for r in am_results),
        "time_intervals": sum(r["time_intervals"] for r in am_results),
        "median_ms": round(sorted(am_times)[len(am_times) // 2], 2) if am_times else 0,
        **summarize_rule_results(am_results),
    }
    report = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "note": "공개 파일을 내려받아 분석만 했다 — 파일 내용은 저장소에 넣지 않된다 (manifest 에 URL 만)",
        "policy_assumed": {"scrape_interval": "15s", "evaluation_interval": "1m", "now": "2026-12-26T00:00:00Z"},
        "rules": {"summary": rule_summary, "files": [{k: v for k, v in r.items() if k != "findings"} for r in rule_results]},
        "alertmanager": {"summary": am_summary,
                         "files": [{k: v for k, v in r.items() if k != "findings"} for r in am_results]},
    }
    out = Path(args.report)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    # 간단 출력
    print(f"규칙 파일 {rule_summary['files']}개 · 그룹 {totals['groups']} · 규칙 {totals['rules']} "
          f"(알림 {totals['alerts']} · 녹화 {totals['records']}) · 식 {totals['exprs']} (실패 {totals['expr_errors']})")
    print(f"  판정 통과 {rule_summary['verdicts']['pass']} · 주의 {rule_summary['verdicts']['warn']} · 보류 {rule_summary['verdicts']['hold']}"
          f" · {rule_summary['ms_per_file']}ms/파일")
    print("  상위: " + ", ".join(f"{k} {v}" for k, v in rule_summary["top_rules"][:12]))
    print(f"Alertmanager {am_summary['files']}개 · 라우트 {am_summary['routes']} · 수신자 {am_summary['receivers']} · "
          f"억제 {am_summary['inhibit_rules']} · 판정 통과 {am_summary['verdicts']['pass']} · 주의 {am_summary['verdicts']['warn']} · 보류 {am_summary['verdicts']['hold']}")
    print("  상위: " + ", ".join(f"{k} {v}" for k, v in am_summary["top_rules"][:12]))
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
