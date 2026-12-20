#!/usr/bin/env python3
"""공개 .ics 코퍼스를 한 번에 재는 탐침 — 파일은 저장소에 넣지 않고 숫자만 남긴다.

    python3 tools/corpus_probe.py --dir /path/to/corpus --out work/corpus-report.json
    python3 tools/corpus_probe.py --dir /path/to/feeds --out work/feeds-report.json --label feeds
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ics_guard import audit_bytes  # noqa: E402


def probe(root: Path, label: str) -> dict:
    files = sorted(p for p in root.rglob("*.ics"))
    rows: list[dict] = []
    errors: list[dict] = []
    rule_counts: Counter = Counter()
    verdicts: Counter = Counter()
    scores: list[int] = []
    times: list[float] = []
    rrule_events = 0
    events_total = 0
    vtz_total = 0
    dst_series = 0
    floating = 0
    gaps = 0
    ambiguous = 0
    t0 = time.perf_counter()
    for path in files:
        raw = path.read_bytes()
        start = time.perf_counter()
        try:
            audit = audit_bytes(raw, path=str(path))
        except Exception as exc:  # pragma: no cover - 탐침용
            errors.append({"file": str(path.relative_to(root)), "error": repr(exc)})
            continue
        times.append((time.perf_counter() - start) * 1000)
        verdicts[audit.verdict] += 1
        scores.append(audit.score)
        events_total += len(audit.events)
        vtz_total += len(audit.resolver.vtimezones)
        for f in audit.findings:
            rule_counts[f.id] += 1
        for ev in audit.events:
            if ev.rrules:
                rrule_events += 1
            if ev.kind == "floating":
                floating += 1
            if ev.wall_state == "gap":
                gaps += 1
            if ev.wall_state == "ambiguous":
                ambiguous += 1
            pr = audit.probes.get(ev.index)
            if ev.is_recurring and pr and len(pr.offsets) > 1:
                dst_series += 1
        rows.append({"file": str(path.relative_to(root)), "bytes": len(raw), "score": audit.score,
                     "verdict": audit.verdict, "events": len(audit.events),
                     "rules": [f.id for f in audit.findings]})
    elapsed = time.perf_counter() - t0
    report = {
        "label": label,
        "files": len(files), "ok": len(rows), "errors": errors,
        "bytes": sum(r["bytes"] for r in rows),
        "verdicts": dict(verdicts),
        "score_median": statistics.median(scores) if scores else None,
        "score_min": min(scores) if scores else None,
        "score_max": max(scores) if scores else None,
        "events": events_total, "rrule_events": rrule_events, "vtimezones": vtz_total,
        "dst_shift_series": dst_series, "floating_events": floating,
        "gap_events": gaps, "ambiguous_events": ambiguous,
        "ms_median": round(statistics.median(times), 2) if times else None,
        "ms_total": round(elapsed * 1000, 1),
        "top_rules": [{"id": k, "count": v} for k, v in rule_counts.most_common(40)],
        "files_detail": rows,
    }
    return report


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--out", default="work/corpus-report.json")
    ap.add_argument("--label", default="corpus")
    args = ap.parse_args()
    report = probe(Path(args.dir), args.label)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = {k: v for k, v in report.items() if k not in ("files_detail", "top_rules")}
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print("top rules:", ", ".join(f"{r['id']}={r['count']}" for r in report["top_rules"][:20]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
