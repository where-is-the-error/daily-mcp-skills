"""명령줄 — MCP 없이도 같은 판정을 얻는다.

    photo-guard check 사진.jpg
    photo-guard strip 사진.jpg --out 보낼것.jpg
    photo-guard compare 사진.jpg 보낼것.jpg
"""

from __future__ import annotations

import argparse
import sys

from . import report as reportmod
from . import rules as rulesmod
from .audit import audit
from .model import PhotoError, load
from .strip import apply, compare_photos as compare_impl, plan


def _open(path: str):
    try:
        return load(path)
    except (PhotoError, OSError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        raise SystemExit(3)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="photo-guard", description="사진을 보내기 전에 무엇이 같이 가는지 잰다")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("check", help="규칙 48종으로 점수·판정")
    c.add_argument("file")
    c.add_argument("--severity", default="info", choices=["info", "warn", "block"])

    for name in ("where", "device", "thumb", "fields"):
        s = sub.add_parser(name)
        s.add_argument("file")
        if name == "fields":
            s.add_argument("--limit", type=int, default=60)

    s = sub.add_parser("plan", help="지울 칸 미리 보기 (dry run)")
    s.add_argument("file")
    s.add_argument("--only", default="", choices=["", "exif"])
    s.add_argument("--no-icc", action="store_true")
    s.add_argument("--no-orientation", action="store_true")

    s = sub.add_parser("strip", help="새 파일에 지우기 적용")
    s.add_argument("file")
    s.add_argument("--out", required=True)
    s.add_argument("--only", default="", choices=["", "exif"])
    s.add_argument("--no-icc", action="store_true")
    s.add_argument("--no-orientation", action="store_true")

    s = sub.add_parser("compare", help="전/후 다시 재기")
    s.add_argument("before")
    s.add_argument("after")

    s = sub.add_parser("rules", help="규칙 목록")
    s.add_argument("--domain", default="")

    sub.add_parser("overview", help="이 도구가 서는 자리")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "overview":
        print(reportmod.LIMITS.strip())
        return 0
    if args.cmd == "rules":
        rows = [r for r in rulesmod.catalog_rows() if not args.domain or r["domain"] == args.domain]
        for r in rows:
            print(f"[{r['severity']}] {r['id']} ({r['domain']}) — {r['title']}")
            print(f"    왜: {r['lesson']}")
            print(f"    문제 아닌 때: {r['fine_when']}")
            print(f"    고치기: {r['fix']}")
        print(f"\n규칙 {len(rows)}종")
        return 0
    if args.cmd == "check":
        photo = _open(args.file)
        a = audit(photo)
        print(reportmod.render_audit(a, severity=args.severity))
        return 2 if a.verdict == "보류" else 0
    if args.cmd == "where":
        print(reportmod.render_location(_open(args.file)))
        return 0
    if args.cmd == "device":
        print(reportmod.render_device(_open(args.file)))
        return 0
    if args.cmd == "thumb":
        print(reportmod.render_thumbnail(_open(args.file)))
        return 0
    if args.cmd == "fields":
        print(reportmod.render_fields(_open(args.file), limit=args.limit))
        return 0
    if args.cmd == "plan":
        photo = _open(args.file)
        p = plan(photo, keep_icc=not args.no_icc,
                 repair_orientation=not args.no_orientation, only=args.only)
        print(reportmod.render_plan(p))
        return 0
    if args.cmd == "strip":
        photo = _open(args.file)
        try:
            result = apply(photo, args.out, keep_icc=not args.no_icc,
                           repair_orientation=not args.no_orientation, only=args.only)
        except (PhotoError, OSError) as exc:
            print(f"오류: {exc}", file=sys.stderr)
            return 3
        print(reportmod.render_strip(result))
        return 0 if result.after.field_count() == 0 else 2
    if args.cmd == "compare":
        before = _open(args.before)
        after = _open(args.after)
        d = compare_impl(before, after)
        print(f"점수 {d['before_score']} → {d['after_score']} · 판정 {d['before_verdict']} → {d['after_verdict']}")
        print(f"막음 {d['before_counts']['block']} → {d['after_counts']['block']} · "
              f"주의 {d['before_counts']['warn']} → {d['after_counts']['warn']}")
        print(f"메타데이터 필드 {d['before_fields']} → {d['after_fields']}")
        print(f"크기 {d['before_size']:,}B → {d['after_size']:,}B")
        print(f"위경도 {' + '.join(d['gps_before']) or '없음'} → {' + '.join(d['gps_after']) or '없음'}")
        if d["pixel_same"]:
            pixel = "동일(회전 보정 후 · 재인코딩)" if d["orientation_before"] != 1 else "동일"
        else:
            pixel = f"보이는 사진 기준 평균 차이 {d['pixel_mean']}/255"
        print(f"픽셀 {pixel}")
        if d["upright_lost"]:
            print(f"주의 — Orientation={d['orientation_before']} 표시가 사라졌는데 픽셀은 그대로입니다 (사진이 눕습니다)")
        print(f"사라진 규칙 {', '.join(d['lost_rules']) or '없음'} · 새로 걸린 규칙 {', '.join(d['new_rules']) or '없음'}")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
