#!/usr/bin/env python3
"""공개 저장소에서 모은 cron 을 재 본다 (데이터는 저장소에 넣지 않는다).

    python3 tools/fetch_corpus.py          # 먼저
    python3 tools/corpus_probe.py --corpus /workspace/.tmp-day20/corpus

세는 것
  · 워크플로의 `on.schedule.cron` — 파싱 실패, 정각(분 0) 비율, 일+요일 동시 지정, 31일,
    5분 미만 간격, concurrency 없음
  · 시스템 crontab 파일 — 작업 수, 읽지 못한 줄, `@reboot`, 분 0 비율, 일+요일 동시 지정
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import yaml

from cron_guard import cron as cronmod
from cron_guard import crontab as crontabmod

CRON_LINE = re.compile(r"^\s*-\s*cron:\s*(.+?)\s*$")


def workflow_crons(folder: Path) -> tuple[list[tuple[str, str]], dict[str, int]]:
    """(표현, 파일) 목록과 워크플로 단위 통계."""
    found: list[tuple[str, str]] = []
    stats = Counter()
    for path in sorted(folder.rglob("*.y*ml")):
        text = path.read_text(encoding="utf-8", errors="replace")
        if "schedule" not in text and "cron" not in text:
            continue
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError:
            stats["yaml_error"] += 1
            continue
        if not isinstance(data, dict):
            continue
        on_value = data.get("on", data.get(True))
        schedules = on_value.get("schedule") if isinstance(on_value, dict) else None
        if not schedules:
            continue
        stats["workflows"] += 1
        if not data.get("concurrency"):
            stats["no_concurrency"] += 1
        if isinstance(schedules, list) and len(schedules) > 1:
            stats["multi_schedule"] += 1
        for item in schedules:
            if isinstance(item, dict) and "cron" in item:
                found.append((str(item["cron"]).strip(), str(path)))
    return found, dict(stats)


def probe_workflows(folder: Path) -> dict:
    expressions, stats = workflow_crons(folder)
    result = Counter(stats)
    minutes_zero = 0
    dom_dow = 0
    dom_31 = 0
    under5 = 0
    invalid: list[tuple[str, str, str]] = []
    descs = Counter()
    for expression, path in expressions:
        schedule = cronmod.parse_expression(expression, tz="UTC")
        if not schedule.ok:
            invalid.append((expression, path, schedule.issues[0].message if schedule.issues else "?"))
            continue
        if schedule.minute and 0 in schedule.minute.values and schedule.minute.values == {0}:
            minutes_zero += 1
        if schedule.or_days:
            dom_dow += 1
        if schedule.dom and 31 in schedule.dom.values and not schedule.dom.star:
            dom_31 += 1
        descs[cronmod.describe(schedule)] += 1
        runs = cronmod.next_runs(schedule, __import__("datetime").datetime(2026, 1, 1),
                                 2, "UTC")
        if len(runs) == 2 and (runs[1] - runs[0]).total_seconds() / 60 < 5:
            under5 += 1
    result.update({
        "expressions": len(expressions),
        "unique": len({item[0] for item in expressions}),
        "invalid": len(invalid),
        "minute_zero": minutes_zero,
        "dom_dow_or": dom_dow,
        "dom_31": dom_31,
        "under_5min": under5,
    })
    return {"stats": dict(result), "invalid": invalid[:10], "top": descs.most_common(8)}


def probe_crontabs(folder: Path) -> dict:
    result = Counter()
    skipped: list[tuple[str, int, int]] = []
    for path in sorted(folder.rglob("*")):
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        cronfile = crontabmod.parse_crontab(text, str(path))
        result["files"] += 1
        # 문서·설정 설명을 crontab 으로 착각해 받은 파일은 따로 센다
        if len(cronfile.issues) > len(cronfile.entries):
            skipped.append((path.name, len(cronfile.entries), len(cronfile.issues)))
            continue
        result["crontab_files"] += 1
        result["entries"] += len(cronfile.entries)
        result["reboot"] += len(cronfile.reboot_only())
        result["issues"] += len(cronfile.issues)
        result.update({f"issue:{issue.kind}": 1 for issue in cronfile.issues})
        for entry in cronfile.entries:
            if not entry.schedule.ok:
                continue
            result["valid"] += 1
            if entry.schedule.minute and entry.schedule.minute.values == {0}:
                result["minute_zero"] += 1
            if entry.schedule.or_days:
                result["dom_dow_or"] += 1
            if entry.schedule.dom and not entry.schedule.dom.star and 31 in entry.schedule.dom.values:
                result["dom_31"] += 1
    return {"stats": dict(result), "skipped": skipped[:12]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", default="/workspace/.tmp-day20/corpus")
    parser.add_argument("--json", default="")
    args = parser.parse_args(argv)
    root = Path(args.corpus)
    if not root.exists():
        raise SystemExit(f"{root} 가 없습니다 — tools/fetch_corpus.py 를 먼저 실행하세요")

    started = time.perf_counter()
    workflows = probe_workflows(root / "workflows")
    crontabs = probe_crontabs(root / "crontabs")
    elapsed = time.perf_counter() - started

    print("== GitHub Actions 워크플로 ==")
    for key, value in sorted(workflows["stats"].items()):
        print(f"  {key:<18} {value}")
    print("  많이 쓴 표현:")
    for desc, count in workflows["top"]:
        print(f"    {count:>3}  {desc}")
    if workflows["invalid"]:
        print("  읽지 못한 표현:")
        for expression, path, message in workflows["invalid"]:
            print(f"    `{expression}` — {message} ({Path(path).parent.name})")

    print("\n== 시스템 crontab ==")
    for key, value in sorted(crontabs["stats"].items()):
        print(f"  {key:<18} {value}")
    if crontabs["skipped"]:
        print("  crontab 이 아닌 파일로 본 것:")
        for name, entries, issues in crontabs["skipped"]:
            print(f"    {name} — 작업 {entries} · 문제 {issues}")

    print(f"\n걸린 시간 {elapsed:.2f}초")
    if args.json:
        payload = {"workflows": workflows, "crontabs": crontabs, "seconds": round(elapsed, 2)}
        Path(args.json).write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        print(args.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
