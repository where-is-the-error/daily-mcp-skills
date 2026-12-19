"""Command line — check · fix · build · probe · decode · print · scan · rules."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from PIL import Image

from . import audit as audit_mod
from . import encoder as enc
from . import fix as fix_mod
from . import render
from . import report
from . import rules as rules_mod
from .payload import analyze_payload, build_payload

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}


def _print_full(audit, limit: int, width_mm: float | None) -> None:
    print(report.header(audit))
    print(report.summary(audit))
    print()
    print(report.group_table(audit))
    print()
    print(report.findings(audit, limit=limit))
    print()
    print(report.geometry_text(audit))
    print()
    print(report.format_text(audit))
    print()
    print(report.contrast_text(audit))
    print()
    print(report.payload_text(audit))
    print()
    print(report.decode_text(audit))
    print()
    if audit.probe is not None:
        print(report.probe_text(audit))
    if width_mm is not None:
        print()
        print(report.print_text(audit, width_mm=width_mm))
    print()
    print(report.LIMITS)


def cmd_check(args) -> int:
    audit = audit_mod.audit_image(args.image, probe=not args.no_probe)
    if args.json:
        print(report.to_json(audit))
        return 0
    _print_full(audit, args.limit, args.width_mm)
    return 0


def cmd_fix(args) -> int:
    audit = audit_mod.audit_image(args.image)
    result = fix_mod.write_fixed_image(audit, args.out, ecc=args.ecc or None,
                                       scale=args.scale or None, border=args.border)
    print(report.fix_result_text(result))
    return 0


def cmd_build(args) -> int:
    payload = args.payload
    if args.type:
        params = json.loads(args.params or "{}")
        payload = build_payload(args.type, params)
    if not payload:
        print("오류: --payload 또는 --type/--params 가 필요합니다", file=sys.stderr)
        return 2
    symbol = enc.encode(payload, ecc=args.ecc)
    out = Path(args.out)
    render.save_png(symbol, out, scale=args.scale, border=args.border)
    audit = audit_mod.audit_image(out)
    print(f"만든 파일 {out} · 버전 {symbol.version} · {symbol.size}×{symbol.size} 모듈 · {symbol.ecc} · 마스크 {symbol.mask}")
    print(report.summary(audit))
    if args.verbose:
        print(report.findings(audit, limit=args.limit))
    return 0


def cmd_probe(args) -> int:
    audit = audit_mod.audit_image(args.image)
    print(report.probe_text(audit))
    print(report.print_text(audit, width_mm=args.width_mm))
    return 0


def cmd_decode(args) -> int:
    audit = audit_mod.audit_image(args.image, probe=False)
    print(report.decode_text(audit))
    if audit.decoded_text() is not None:
        print(report.payload_text(audit))
    return 0


def cmd_print(args) -> int:
    audit = audit_mod.audit_image(args.image, probe=False)
    print(report.print_text(audit, width_mm=args.width_mm))
    return 0


def cmd_rules(args) -> int:
    for r in rules_mod.by_group(args.group or None):
        print(f"{r.severity:<5} {r.group:<9} {r.id:<26} {r.title}")
    print(f"\n규칙 {len(rules_mod.RULES)}개 · "
          + " · ".join(f"{g} {len(rules_mod.by_group(g))}" for g in rules_mod.GROUPS))
    return 0


def cmd_explain(args) -> int:
    r = rules_mod.BY_ID.get(args.rule)
    if r is None:
        print(f"그런 규칙이 없습니다: {args.rule}", file=sys.stderr)
        return 2
    print(f"[{r.id}] {r.title}")
    print(f"영역 {r.group} · 심각도 {r.severity}")
    print(f"괜찮은 조건: {r.fine_when}")
    print(f"할 일: {r.advice}")
    return 0


def cmd_scan(args) -> int:
    root = Path(args.directory)
    files = sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES)
    if not files:
        print("이미지가 없습니다.")
        return 1
    print(f"{'파일':<40}{'점수':>5} {'판정':>5} {'막음':>4}{'주의':>4}  사유")
    for path in files[: args.limit]:
        try:
            audit = audit_mod.audit_image(path, probe=not args.no_probe)
        except Exception as exc:  # noqa: BLE001
            print(f"{path.name:<40}  오류  {exc}")
            continue
        c = audit.counts()
        top = ", ".join(f.id for f in audit.findings if f.severity in ("block", "warn"))[:60]
        print(f"{path.name[:39]:<40}{audit.score:>5} {audit.verdict:>5} {c['block']:>4}{c['warn']:>4}  {top}")
    return 0


def cmd_payload(args) -> int:
    info = analyze_payload(args.text)
    print(f"종류 {info.kind} · {info.char_len}자 / {info.byte_len}바이트")
    if info.url_risks:
        print("주소 위험: " + ", ".join(info.url_risks))
    if info.exposures:
        print("노출: " + ", ".join(info.exposures))
    print(json.dumps(info.fields, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="qr-guard",
                                     description="인쇄·게시하기 전에 이 QR 코드가 실제로 찍히는지 재는 도구")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("check", help="이미지 한 장을 재고 판정")
    p.add_argument("image")
    p.add_argument("--no-probe", action="store_true", help="카메라 시험 생략")
    p.add_argument("--json", action="store_true")
    p.add_argument("--limit", type=int, default=6)
    p.add_argument("--width-mm", type=float, default=None)
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("fix", help="읽은 내용 그대로 새 PNG 를 만들고 다시 잼")
    p.add_argument("image")
    p.add_argument("--out", required=True)
    p.add_argument("--ecc", default="")
    p.add_argument("--scale", type=int, default=0)
    p.add_argument("--border", type=int, default=4)
    p.set_defaults(func=cmd_fix)

    p = sub.add_parser("build", help="내용 또는 구조화 파라미터로 QR PNG 를 만든다")
    p.add_argument("--payload", default="")
    p.add_argument("--type", default="")
    p.add_argument("--params", default="{}")
    p.add_argument("--out", required=True)
    p.add_argument("--ecc", default="Q")
    p.add_argument("--scale", type=int, default=8)
    p.add_argument("--border", type=int, default=4)
    p.add_argument("--verbose", action="store_true")
    p.add_argument("--limit", type=int, default=6)
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("probe", help="카메라 시험과 인쇄 계획")
    p.add_argument("image")
    p.add_argument("--width-mm", type=float, default=None)
    p.set_defaults(func=cmd_probe)

    p = sub.add_parser("decode", help="디코더별로 읽히는 내용")
    p.add_argument("image")
    p.set_defaults(func=cmd_decode)

    p = sub.add_parser("print", help="인쇄 크기·스캔 거리 계획")
    p.add_argument("image")
    p.add_argument("--width-mm", type=float, default=None)
    p.set_defaults(func=cmd_print)

    p = sub.add_parser("rules", help="규칙 목록")
    p.add_argument("--group", default="")
    p.set_defaults(func=cmd_rules)

    p = sub.add_parser("explain", help="규칙 하나 설명")
    p.add_argument("rule")
    p.set_defaults(func=cmd_explain)

    p = sub.add_parser("scan", help="폴더의 이미지를 모두 잼")
    p.add_argument("directory")
    p.add_argument("--no-probe", action="store_true")
    p.add_argument("--limit", type=int, default=200)
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("payload", help="내용 문자열 하나만 분석")
    p.add_argument("text")
    p.set_defaults(func=cmd_payload)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
