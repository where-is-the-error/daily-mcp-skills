#!/usr/bin/env python3
"""우리가 센 '다음 실행'을 croniter 와 대조한다 (croniter 는 대조용, 배포물에 넣지 않는다).

    python3 tools/crosscheck.py --corpus /workspace/.tmp-day20/corpus

- 공개 워크플로의 표현 + 무작위로 만든 표현을, 같은 시작 시각에서 20회씩 비교한다.
- 시간대는 Asia/Seoul(서머타임 없음)과 America/New_York(있음) 둘로 나눠 센다.
- 어긋난 것은 이유를 함께 적는다 — 대부분 서머타임의 '없는 시각' 처리 차이다.
"""

from __future__ import annotations

import argparse
import sys
import random
from datetime import datetime
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
from zoneinfo import ZoneInfo

from croniter import croniter

from cron_guard import cron as cronmod
from corpus_probe import workflow_crons  # 같은 폴더의 수집기

START = datetime(2026, 1, 1, 0, 0)

MINUTES = ["0", "5", "*/5", "*/15", "30", "5,35", "0-30/10", "17", "*"]
HOURS = ["*", "0", "3", "*/2", "9-18", "0,12", "23", "*/6"]
DOMS = ["*", "1", "15", "28-31", "*/2", "31", "29"]
MONTHS = ["*", "1", "1,7", "*/3", "2", "12"]
DOWS = ["*", "1-5", "0", "1", "6,0", "SUN", "MON-FRI"]


def _has_dst(tz: str) -> bool:
    zone = ZoneInfo(tz)
    return datetime(2026, 1, 15, tzinfo=zone).utcoffset() != datetime(2026, 7, 15, tzinfo=zone).utcoffset()


def generated(count: int, seed: int = 20) -> list[str]:
    rng = random.Random(seed)
    out: list[str] = []
    seen: set[str] = set()
    while len(out) < count:
        expression = f"{rng.choice(MINUTES)} {rng.choice(HOURS)} {rng.choice(DOMS)} " \
                     f"{rng.choice(MONTHS)} {rng.choice(DOWS)}"
        if expression in seen:
            continue
        seen.add(expression)
        out.append(expression)
    return out


def compare_one(expression: str, tz: str, count: int = 20) -> dict:
    zone = ZoneInfo(tz)
    start = START.replace(tzinfo=zone)
    schedule = cronmod.parse_expression(expression, tz=tz)
    if not schedule.ok:
        return {"expression": expression, "tz": tz, "ok": False, "reason": "parse-fail"}
    ours = cronmod.next_runs(schedule, start, count, tz)
    theirs = []
    iterator = croniter(expression, start)
    for _ in range(count):
        try:
            theirs.append(iterator.get_next(datetime))
        except (ValueError, OverflowError):
            break
    pairs = min(len(ours), len(theirs))
    same = sum(1 for left, right in zip(ours[:pairs], theirs[:pairs])
               if left.astimezone(zone) == right.astimezone(zone))
    mismatch = None
    for left, right in zip(ours[:pairs], theirs[:pairs]):
        if left.astimezone(zone) != right.astimezone(zone):
            mismatch = (left, right)
            break
    return {"expression": expression, "tz": tz, "ok": True, "ours": len(ours), "theirs": len(theirs),
            "pairs": pairs, "same": same, "mismatch": mismatch,
            "horizon": len(ours) < count,
            "dst": _has_dst(tz)}


def run(expressions: list[str], tz: str, count: int) -> dict:
    total_pairs = same = 0
    mismatches = []
    empty_both = 0
    horizon_limited = 0
    for expression in expressions:
        result = compare_one(expression, tz, count)
        if not result["ok"]:
            continue
        if result["ours"] == 0 and result["theirs"] == 0:
            empty_both += 1
            continue
        total_pairs += result["pairs"]
        same += result["same"]
        if result["horizon"]:
            horizon_limited += 1
        if result["mismatch"]:
            schedule = cronmod.parse_expression(expression, tz=tz)
            star_dom = schedule.dom is not None and schedule.dom.raw.startswith("*") and schedule.dom.raw != "*"
            star_dow = schedule.dow is not None and schedule.dow.raw.startswith("*") and schedule.dow.raw != "*"
            result["family"] = "dom-step" if (star_dom or star_dow) else (
                "dst" if result["dst"] else "other")
            mismatches.append(result)
    families: dict[str, int] = {}
    for item in mismatches:
        families[item.get("family", "other")] = families.get(item.get("family", "other"), 0) + 1
    return {"tz": tz, "expressions": len(expressions), "empty_both": empty_both,
            "agree_expressions": len(expressions) - len(mismatches), "families": families,
            "horizon_limited": horizon_limited, "pairs": total_pairs, "same": same,
            "rate": (100.0 * same / total_pairs) if total_pairs else 100.0,
            "mismatches": mismatches}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", default="/workspace/.tmp-day20/corpus")
    parser.add_argument("--generated", type=int, default=300)
    parser.add_argument("--count", type=int, default=20)
    args = parser.parse_args(argv)

    corpus_expressions: list[str] = []
    folder = Path(args.corpus) / "workflows"
    if folder.exists():
        corpus_expressions = [item[0] for item in workflow_crons(folder)[0]]
    expressions = corpus_expressions + generated(args.generated)
    print(f"표현 {len(expressions)}개 (공개 {len(corpus_expressions)} · 생성 {len(expressions) - len(corpus_expressions)})"
          f" × 다음 {args.count}회")

    for tz in ("Asia/Seoul", "America/New_York"):
        result = run(expressions, tz, args.count)
        print(f"\n[{tz}] 비교한 쌍 {result['pairs']:,} · 일치 {result['same']:,} "
              f"→ {result['rate']:.2f}% · 양쪽 다 '없음' {result['empty_both']}개 · "
              f"9년 안에 {args.count}회가 안 되는 표현 {result['horizon_limited']}개")
        for item in result["mismatches"][:6]:
            left, right = item["mismatch"] if item["mismatch"] else (None, None)
            print(f"  `{item['expression']}` — 우리 {left} / croniter {right}")
        if len(result["mismatches"]) > 6:
            print(f"  … 어긋난 표현 {len(result['mismatches'])}개 중 6개만")
        print(f"  표현 단위 일치 {result['agree_expressions']}/{result['expressions']} "
              f"· 어긋난 까닭 {result['families']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
