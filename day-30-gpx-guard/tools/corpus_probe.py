#!/usr/bin/env python3
"""공개 GPX 코퍼스 실측 — 이 도구가 실제 파일에서 무엇을 잡는지 센다.

    python3 tools/fetch_corpus.py
    python3 tools/corpus_probe.py            # work/corpus-report.json + 사람이 읽는 요약

파일은 저장소에 넣지 않는다. 여기서 나온 숫자만 README·릴스에 쓴다.
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter
from pathlib import Path

from gpx_guard import bundle, gpx as gpx_mod, rules

CLEAN_CREATORS = {"gpx-guard"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", default="work/corpus")
    parser.add_argument("--out", default="work/corpus-report.json")
    parser.add_argument("--home", default="")
    args = parser.parse_args(argv)

    corpus = Path(args.corpus)
    files = sorted(path for path in corpus.glob("*.gpx"))
    home = None
    if args.home:
        lat, lon = (float(part) for part in args.home.split(","))
        home = (lat, lon)

    audits = []
    for path in files:
        audits.append(bundle.audit_file(path, home=home, tz="Asia/Seoul"))

    readable = [audit for audit in audits if audit.readable]
    unreadable = [audit for audit in audits if not audit.readable]
    combined = [f for audit in audits for f in audit.findings]
    rule_counts = Counter(f.rule for f in combined)
    severity = Counter(f.severity for f in combined)
    verdicts = Counter(audit.verdict for audit in audits)

    def rate(rule: str) -> tuple[int, float]:
        hits = rule_counts.get(rule, 0)
        return hits, (hits / len(readable) * 100 if readable else 0.0)

    round_trips = [a for a in readable if a.place and a.place.round_trip]
    dwells = [a for a in readable if a.place and a.place.start_dwell.seconds >= 120]
    authored = [a for a in readable
                if a.gpx.metadata.get("author_name") or a.gpx.metadata.get("author_email")]
    creators = Counter(a.gpx.creator for a in readable if a.gpx.creator)
    heart = [a for a in readable if a.meta and any(
        key.rsplit("/", 1)[-1].lower() == "hr" for key in a.meta.extensions)]
    extensions = Counter()
    for audit in readable:
        if audit.meta:
            for key in audit.meta.extensions:
                extensions[key.rsplit("/", 1)[-1]] += 1
    spikes = [a for a in readable if a.quality and a.quality.spikes]
    total_points = sum(a.measurement.points for a in readable if a.measurement)
    total_distance = sum(a.measurement.distance for a in readable if a.measurement)
    elapsed = [a.measurement.elapsed for a in readable
               if a.measurement and a.measurement.elapsed]
    errors = [(a.name, a.gpx.parse_error) for a in unreadable]

    block_files = [a.name for a in readable if a.counts()["block"]]
    report = {
        "corpus": str(corpus),
        "files": len(files),
        "readable": len(readable),
        "unreadable": len(unreadable),
        "errors": errors,
        "points": total_points,
        "distance_km": round(total_distance / 1000, 1),
        "elapsed_hours": round(sum(elapsed) / 3600, 1) if elapsed else 0,
        "verdicts": dict(verdicts),
        "severity": dict(severity),
        "round_trips": {"count": len(round_trips),
                        "rate": round(len(round_trips) / len(readable) * 100, 1) if readable else 0,
                        "files": [a.name for a in round_trips]},
        "start_dwell": {"count": len(dwells),
                        "files": [a.name for a in dwells]},
        "author": {"count": len(authored), "files": [a.name for a in authored]},
        "creators": dict(creators.most_common(12)),
        "heart_rate": len(heart),
        "extensions": dict(extensions.most_common(12)),
        "speed_spikes": {"files": len(spikes),
                         "rate": round(len(spikes) / len(readable) * 100, 1) if readable else 0},
        "block_files": len(block_files),
        "rules": {rule.rule: {"hits": rule_counts.get(rule.rule, 0),
                              "rate": round(rule_counts.get(rule.rule, 0) / len(readable) * 100, 1)
                              if readable else 0.0,
                              "severity": rule.severity,
                              "title": rule.title}
                  for rule in rules.all_rules()},
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"파일 {report['files']}개 · 읽음 {report['readable']} · 못 읽음 {report['unreadable']}")
    print(f"점 {total_points:,} · 거리 {report['distance_km']}km · 판정 {report['verdicts']}")
    print(f"왕복 {len(round_trips)} ({report['round_trips']['rate']}%) · 출발 머묾 {len(dwells)} · "
          f"작성자 {len(authored)} · 심박 {len(heart)} · 속도 튐 {len(spikes)}")
    print(f"막음이 하나라도 있는 파일 {len(block_files)} / {len(readable - unreadable) if False else len(readable)}")
    for rule_id, data in sorted(report["rules"].items(), key=lambda item: -item[1]["hits"])[:12]:
        if data["hits"]:
            print(f"  {rule_id:24s} {data['hits']:4d}  {data['rate']:5.1f}%  {data['title']}")
    if errors:
        print("읽지 못한 파일:")
        for name, error in errors:
            print(f"  {name}: {error}")
    print(f"→ {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
