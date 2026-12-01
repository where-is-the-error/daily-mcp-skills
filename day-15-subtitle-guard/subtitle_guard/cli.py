"""명령줄 — `check` 로 재고, `fix` 로 고치고(dry run 기본), `compare` 로 전후를 본다."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import emit, profiles, rules
from .audit import audit as run_audit
from .audit import report_text as audit_text
from .compare import compare as run_compare
from .fix import changes_csv, changes_text, plan as build_plan
from .models import Subtitle
from .parse import parse_file, parse_scenes


def _load(path: str, profile_key: str, scenes: str = "") -> tuple[Subtitle, profiles.Profile, str]:
    subtitle = parse_file(path)
    if scenes:
        subtitle = Subtitle(**{**subtitle.__dict__, "scenes": parse_scenes(scenes)})
    profile, reason = profiles.resolve(profile_key, subtitle.cues)
    return subtitle, profile, reason


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--profile", default="auto", help="auto · film · vertical · shorts")
    parser.add_argument("--children", action="store_true", help="아동 기준(읽기 속도 상한이 낮아짐)")
    parser.add_argument("--media", type=float, default=None, help="영상 길이(초) — 있으면 끝을 넘는 큐를 잡는다")
    parser.add_argument("--scenes", default="", help="장면 표 JSON (시작·끝·문구)")
    parser.add_argument("--json", action="store_true", help="기계가 읽을 JSON 으로")


def cmd_check(args: argparse.Namespace) -> int:
    subtitle, profile, reason = _load(args.file, args.profile, args.scenes)
    report = run_audit(subtitle, profile, profile_reason=reason, children=args.children,
                       media_ms=int(args.media * 1000) if args.media else None)
    if args.json:
        payload = {
            "file": str(args.file),
            "profile": profile.key,
            "profile_reason": reason,
            "score": report.score,
            "verdict": report.verdict,
            "counts": report.counts(),
            "stats": report.stats.__dict__,
            "findings": [finding.__dict__ | {"severity_label": rules.SEVERITY_LABEL[finding.severity]}
                         for finding in report.findings],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(audit_text(report, Path(args.file).name))
    return 0 if report.verdict != "보류" else 2


def cmd_fix(args: argparse.Namespace) -> int:
    subtitle, profile, reason = _load(args.file, args.profile, args.scenes)
    media = int(args.media * 1000) if args.media else None
    before = run_audit(subtitle, profile, profile_reason=reason, children=args.children, media_ms=media)
    plan_ = build_plan(subtitle, profile, strip_markup=args.strip_markup)
    print(audit_text(before, Path(args.file).name))
    print()
    print(changes_text(plan_))
    after = run_audit(plan_.fixed, profile, children=args.children, media_ms=media)
    comparison = run_compare(subtitle, plan_.fixed, profile, children=args.children, media_ms=media)
    print()
    print(comparison.text(Path(args.file).name))
    if args.apply:
        out = Path(args.out) if args.out else Path(args.file).with_suffix(".fixed.srt")
        path = emit.write(plan_.fixed, out, "srt")
        changes_path = path.with_suffix(".changes.csv")
        changes_path.write_text(changes_csv(plan_), encoding="utf-8")
        print()
        print(f"저장: {path}")
        print(f"변경 기록: {changes_path}")
        print(f"고친 뒤 판정: {after.score}/100 · {after.verdict}")
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    before_sub = parse_file(args.before)
    after_sub = parse_file(args.after)
    if args.scenes:
        scenes = parse_scenes(args.scenes)
        before_sub = Subtitle(**{**before_sub.__dict__, "scenes": scenes})
        after_sub = Subtitle(**{**after_sub.__dict__, "scenes": scenes})
    profile, _ = profiles.resolve(args.profile, before_sub.cues)
    comparison = run_compare(before_sub, after_sub, profile, children=args.children,
                             media_ms=int(args.media * 1000) if args.media else None)
    print(comparison.text(f"{Path(args.before).name} → {Path(args.after).name}"))
    return 0


def cmd_rules(args: argparse.Namespace) -> int:
    current = None
    for info in rules.catalog():
        if info.group != current:
            current = info.group
            print(f"\n[{current}]")
        print(f"  {info.severity:<5} {info.id:<22} {info.title}")
        print(f"        재는 것: {info.checks}")
        print(f"        문제 아닌 때: {info.fine_when}")
    print(f"\n규칙 {len(rules.RULES)}종")
    return 0


def cmd_overview(args: argparse.Namespace) -> int:
    print(OVERVIEW)
    return 0


OVERVIEW = """\
subtitle-guard — 올리기 전에 자막이 '읽히는지' 잰다.

1. check 로 SRT/VTT 한 편을 재세요: 점수·판정(통과·주의·보류), 읽기 속도(단위/초),
   줄 길이·줄 수, 겹침·간격, 장면 경계(장면 표를 주면).
2. 같은 파일을 --profile film · vertical · shorts 로 각각 재 보세요. 기준이 바뀌면 판정이 바뀝니다.
3. fix 는 dry run 으로 무엇을 바꿀지 먼저 보여 주고, --apply 로 `.fixed.srt` 와
   `.changes.csv` 를 씁니다. 글자는 새로 쓰지 않고, 사라진 어절을 0으로 유지합니다.
4. compare 는 고치기 전/후를 같은 저울로 다시 재서 좋아진 것과 나빠진 것을 같이 보여 줍니다.

재는 것: 큐의 시간, 글자 수(Netflix 한국어 셈), 줄 수·줄 길이, 간격·겹침, 장면 경계.
재지 않는 것: 오디오와의 동기화(소리를 듣지 않음), 번역·의미, 화면 위 실제 위치(픽셀).
"""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="subtitle-guard",
                                     description="자막이 읽히는지 재고, 시간과 줄만 고친다.")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="한 편을 재고 판정한다")
    check.add_argument("file")
    _add_common(check)
    check.set_defaults(func=cmd_check)

    fix = sub.add_parser("fix", help="고칠 계획을 보여 주고(기본 dry run) 적용한다")
    fix.add_argument("file")
    _add_common(fix)
    fix.add_argument("--apply", action="store_true", help="실제로 쓴다")
    fix.add_argument("--out", default="", help="저장 경로 (기본: <이름>.fixed.srt)")
    fix.add_argument("--strip-markup", action="store_true", help="<i> 같은 태그를 걷어낸다")
    fix.set_defaults(func=cmd_fix)

    compare = sub.add_parser("compare", help="전/후를 같은 기준으로 다시 잰다")
    compare.add_argument("before")
    compare.add_argument("after")
    _add_common(compare)
    compare.set_defaults(func=cmd_compare)

    rules_parser = sub.add_parser("rules", help="규칙 목록과 '문제 아닌 때'")
    rules_parser.set_defaults(func=cmd_rules)

    overview = sub.add_parser("overview", help="이 도구가 하는 일·하지 않는 일")
    overview.set_defaults(func=cmd_overview)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (FileNotFoundError, KeyError, ValueError) as exc:
        print(f"⚠️ {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
