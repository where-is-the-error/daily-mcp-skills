#!/usr/bin/env python3
"""공개 코퍼스 실측 — AWS 관리형 정책 1,735개를 iam-guard 로 읽는다.

    python3 tools/corpus_probe.py --corpus /path/to/iam-dataset/aws/managedpolicies \
        --out work/corpus-report.json

코퍼스는 iann0036/iam-dataset (MIT) 의 `aws/managedpolicies/*.json` — 2026-12-31 스냅샷.
각 파일은 `{ "document": {정책 JSON}, "privesc": bool, ... }` 래퍼다(원문은 저장소에 넣지 않는다).
"""

from __future__ import annotations

import argparse
import collections
import json
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

import sys
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))

from iam_guard.audit import audit_policy
from iam_guard.policy import load_text
from iam_guard.rule_defs import BLOCK, HOLD, NOTE, WARN


def probe(corpus: Path) -> dict:
    files = sorted(corpus.glob("*.json"))
    started = time.perf_counter()
    records = 0
    parse_failed: list[str] = []
    verdicts = collections.Counter()
    severities = collections.Counter()
    rules = collections.Counter()
    kinds = collections.Counter()
    scores: list[int] = []
    statements = 0
    meta = collections.Counter()
    meta_privesc = collections.Counter()
    size_over = 0
    allow_total = 0
    deny_total = 0
    bad_files: list[str] = []
    for path in files:
        try:
            wrapper = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            bad_files.append(path.name)
            continue
        if isinstance(wrapper, dict) and isinstance(wrapper.get("document"), dict):
            document = wrapper["document"]
        elif isinstance(wrapper, dict) and "Statement" in wrapper:
            document = wrapper
        else:
            bad_files.append(path.name)
            continue
        records += 1
        for key in ("malformed", "privesc", "credentials_exposure", "resource_exposure",
                    "data_access", "deprecated", "grantless"):
            if wrapper.get(key) is True:
                meta[key] += 1
        if wrapper.get("unknown_actions"):
            meta["unknown_actions"] += 1
        if wrapper.get("undocumented_actions") is True:
            meta["undocumented_actions"] += 1
        text = json.dumps(document, ensure_ascii=False)
        doc = load_text(text, name=path.name, context="managed")
        result = audit_policy(doc)
        if any(f.rule == "doc-json-invalid" for f in result.findings):
            parse_failed.append(path.name)
        verdicts[result.verdict] += 1
        scores.append(result.score)
        statements += len(doc.statements)
        allow_total += result.stats.get("allow", 0)
        deny_total += result.stats.get("deny", 0)
        kinds[doc.kind_detected] += 1
        for f in result.findings:
            rules[f.rule] += 1
            severities[f.severity] += 1
        if any(f.rule == "doc-size-over-limit" for f in result.findings):
            size_over += 1
        has_privesc = any(f.rule.startswith("risk-privesc") for f in result.findings)
        if wrapper.get("privesc") is True and has_privesc:
            meta_privesc["both"] += 1
        elif wrapper.get("privesc") is True:
            meta_privesc["dataset_only"] += 1
        elif has_privesc:
            meta_privesc["ours_only"] += 1
        else:
            meta_privesc["neither"] += 1
    elapsed = time.perf_counter() - started
    scores_sorted = sorted(scores)
    median = statistics.median(scores_sorted) if scores_sorted else 0
    return {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "corpus": {
            "name": "iann0036/iam-dataset — aws/managedpolicies",
            "url": "https://github.com/iann0036/iam-dataset/tree/main/aws/managedpolicies",
            "license": "MIT",
            "snapshot_commit": "bcce966a59e10b0bcaf9990d266bb240eb7cf8a2",
            "snapshot_time": "2026-12-31T15:06:20Z",
            "note": "원문 정책은 저장소에 넣지 않는다 — 래퍼의 document 만 읽어 context=managed 로 채점",
        },
        "files": len(files),
        "records": records,
        "bad_files": bad_files,
        "parse_failed": len(parse_failed),
        "statements": statements,
        "allow_statements": allow_total,
        "deny_statements": deny_total,
        "kind_detected": dict(kinds),
        "verdicts": {k: verdicts.get(k, 0) for k in ("pass", "warn", "hold")},
        "severity_totals": {k: severities.get(k, 0) for k in (BLOCK, WARN, NOTE, HOLD)},
        "score": {
            "min": min(scores) if scores else None,
            "median": median,
            "mean": round(sum(scores) / len(scores), 2) if scores else None,
            "max": max(scores) if scores else None,
        },
        "size_over_managed_limit": size_over,
        "findings_total": sum(rules.values()),
        "by_rule": dict(sorted(rules.items(), key=lambda kv: (-kv[1], kv[0]))),
        "by_rule_top": [[k, v] for k, v in sorted(rules.items(), key=lambda kv: (-kv[1], kv[0]))[:25]],
        "dataset_metadata_flags": dict(sorted(meta.items())),
        "privesc_agreement_with_dataset_flag": dict(meta_privesc),
        "timing": {
            "total_seconds": round(elapsed, 3),
            "per_file_ms": round(elapsed / max(1, records) * 1000, 2),
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", required=True, help="managedpolicies 폴더")
    parser.add_argument("--out", default="work/corpus-report.json")
    args = parser.parse_args(argv)
    report = probe(Path(args.corpus))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{out} — 파일 {report['records']} · 문장 {report['statements']:,} · "
          f"판정 {report['verdicts']} · 점수 중앙 {report['score']['median']} · "
          f"{report['timing']['per_file_ms']}ms/파일")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
