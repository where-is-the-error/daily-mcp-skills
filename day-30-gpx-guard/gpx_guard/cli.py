"""명령줄 — MCP 없이도 같은 것을 본다.

    gpx-guard check ride.gpx                 # 점수·판정·걸린 것 (보류 → exit 2)
    gpx-guard measure ride.gpx               # 거리·시간·고도
    gpx-guard privacy ride.gpx --home 37.5,127.0
    gpx-guard scan ~/tracks                  # 여러 파일 + 같은 칸에서 시작하는지
    gpx-guard scrub ride.gpx ride-public.gpx --radius 500 --strip-time
    gpx-guard catalog --area priv
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import bundle, report, rules, scrub

EXIT = {"통과": 0, "주의": 1, "보류": 2}


def _home(value: str | None) -> tuple[float, float] | None:
    if not value:
        return None
    try:
        lat, lon = (float(part) for part in value.replace(" ", "").split(","))
    except ValueError:
        raise ValueError("--home 은 '위도,경도' 형식입니다 (예: 37.5445,127.0370)")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("--home 범위가 이상합니다")
    return lat, lon


def _single_gpx(path: str) -> str:
    """폴더를 주면 그 안의 gpx 하나를 쓴다 — 예제 폴더를 그대로 넘길 수 있게."""
    target = Path(path)
    if not target.is_dir():
        return path
    found = sorted(target.glob("*.gpx"))
    if len(found) == 1:
        return str(found[0])
    raise ValueError(f"{path} 안의 gpx 가 {len(found)}개입니다 — 파일을 지정하거나 `scan` 을 쓰세요")


def _output_path(output: str, source: str) -> str:
    """출력이 폴더면 그 안에 `<원본이름>-public.gpx` 로 쓴다."""
    target = Path(output)
    if output.endswith(("/", "\\")) or target.is_dir():
        return str(target / f"{Path(source).stem}-public.gpx")
    return output


def cmd_check(args: argparse.Namespace) -> int:
    audit = bundle.audit_file(_single_gpx(args.path), home=_home(args.home), tz=args.tz)
    if args.json:
        print(report.render_json(audit.to_dict()))
    elif args.area:
        print(report.render_brief(audit))
        print(report.render_area(audit, args.area, limit=args.limit))
    elif args.measure:
        print(report.render_measure(audit))
    elif args.privacy:
        print(report.render_place(audit))
        print("")
        print(report.render_area(audit, "priv", limit=args.limit))
    else:
        print(report.render_summary(audit, limit=args.limit))
    return EXIT[audit.verdict]


def cmd_scan(args: argparse.Namespace) -> int:
    scan = bundle.scan(args.path, home=_home(args.home), tz=args.tz)
    if args.json:
        print(report.render_json(scan.to_dict()))
    else:
        print(report.render_scan(scan, limit=args.limit))
    return EXIT[scan.worst]


def cmd_scrub(args: argparse.Namespace) -> int:
    source = _single_gpx(args.source)
    output = _output_path(args.output, source)
    cleaned = scrub.clean_and_verify(
        source, output, radius=args.radius, home=_home(args.home),
        strip_time=args.strip_time, strip_ele=args.strip_ele,
        simplify_tolerance=args.simplify, tz=args.tz)
    if args.json:
        print(report.render_json(cleaned.to_dict()))
    else:
        print(report.render_clean(cleaned))
        print(f"→ {Path(output).resolve()}")
    return EXIT[cleaned.after.verdict]


def cmd_catalog(args: argparse.Namespace) -> int:
    print(rules.catalog_text(args.area))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="gpx-guard", description="GPX 를 올리기 전에 읽는 도구")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="점수·판정·걸린 것")
    check.add_argument("path")
    check.add_argument("--json", action="store_true")
    check.add_argument("--area", default=None)
    check.add_argument("--measure", action="store_true")
    check.add_argument("--privacy", action="store_true")
    check.add_argument("--home", default=None)
    check.add_argument("--tz", default=None)
    check.add_argument("--limit", type=int, default=8)
    check.set_defaults(func=cmd_check)

    scan = sub.add_parser("scan", help="폴더의 GPX 를 한 번에")
    scan.add_argument("path")
    scan.add_argument("--json", action="store_true")
    scan.add_argument("--home", default=None)
    scan.add_argument("--tz", default=None)
    scan.add_argument("--limit", type=int, default=10)
    scan.set_defaults(func=cmd_scan)

    clean = sub.add_parser("scrub", help="위치를 지운 새 파일 + 다시 잰 결과")
    clean.add_argument("source")
    clean.add_argument("output")
    clean.add_argument("--radius", type=float, default=scrub.DEFAULT_RADIUS)
    clean.add_argument("--home", default=None)
    clean.add_argument("--strip-time", action="store_true")
    clean.add_argument("--strip-ele", action="store_true")
    clean.add_argument("--simplify", type=float, default=None)
    clean.add_argument("--tz", default=None)
    clean.add_argument("--json", action="store_true")
    clean.set_defaults(func=cmd_scrub)

    catalog = sub.add_parser("catalog", help="규칙 목록")
    catalog.add_argument("--area", default=None)
    catalog.set_defaults(func=cmd_catalog)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, FileNotFoundError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
