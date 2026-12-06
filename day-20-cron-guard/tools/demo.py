#!/usr/bin/env python3
"""예제 before → after 를 같은 기준으로 재고, README 에 쓰는 숫자를 그대로 뽑는다.

    python3 tools/demo.py
"""

from __future__ import annotations

import sys

from datetime import datetime, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from cron_guard import calendar as calendarmod
from cron_guard import collision as collisionmod
from cron_guard import cron as cronmod
from cron_guard import report as reportmod
from cron_guard import rules as rulesmod
from cron_guard.audit import audit_crontab, compare, score, verdict
from cron_guard.crontab import read_crontab

ROOT = Path(__file__).resolve().parent.parent
START = datetime(2026, 12, 6, 1, 0, tzinfo=timezone.utc)


def main() -> int:
    before_file = read_crontab(ROOT / "examples" / "crontab.before", tz="Asia/Seoul")
    after_file = read_crontab(ROOT / "examples" / "crontab.after", tz="Asia/Seoul")
    before = audit_crontab(before_file, start=START, days=30)
    after = audit_crontab(after_file, start=START, days=30)

    print("== 전 ==")
    print(reportmod.render_audit(before, severity="warn"))
    print()
    print("== 후 ==")
    print(reportmod.render_audit(after, severity="info"))
    print()

    counts = {"before": before.counts(), "after": after.counts()}
    print(f"점수 {score(before.findings)} → {score(after.findings)} · "
          f"판정 {verdict(before.findings)} → {verdict(after.findings)} · "
          f"막음 {counts['before']['block']} → {counts['after']['block']} · "
          f"주의 {counts['before']['warn']} → {counts['after']['warn']}")
    print()

    report_before = calendarmod.year_report(
        cronmod.parse_expression("0 4 1 * 1"), 2027, "Asia/Seoul")
    report_after = calendarmod.year_report(
        cronmod.parse_expression("0 4 1 * *"), 2027, "Asia/Seoul")
    print(f"2027년 '0 4 1 * 1' — {report_before.total_runs}일 (일과 요일이 겹친 날 "
          f"{len(report_before.both_days)}일) / '0 4 1 * *' — {report_after.total_runs}일")
    print(f"  '0 0 31 * *' — 2027년 {calendarmod.year_report(cronmod.parse_expression('0 0 31 * *'), 2027, 'Asia/Seoul').total_runs}일, "
          f"도는 날 없는 달 {calendarmod.year_report(cronmod.parse_expression('0 0 31 * *'), 2027, 'Asia/Seoul').zero_months}")
    print()

    run_before = collisionmod.analyse(before_file.scheduled(), START, days=30)
    run_after = collisionmod.analyse(after_file.scheduled(), START, days=30)
    print(f"앞으로 30일 같은 분에 시작하는 순간 {run_before.cluster_count} → {run_after.cluster_count} · "
          f"최대 동시 실행 {run_before.max_concurrency} → {run_after.max_concurrency}")
    compared = compare(before, after, start=START, days=30)
    print(f"앞으로 30일 실행 시각(분) {compared.before_runs} → {compared.after_runs}")
    print(f"규칙 {len(rulesmod.CATALOG)}종 · 영역 {len(rulesmod.areas())}개")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
