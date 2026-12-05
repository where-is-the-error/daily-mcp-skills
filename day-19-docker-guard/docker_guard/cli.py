"""CLI — 같은 판정을 터미널에서.

    docker-guard check Dockerfile --context .
    docker-guard check image.tar
    docker-guard context .
    docker-guard fix Dockerfile --out Dockerfile.fixed
    docker-guard ignore . --out .dockerignore.suggested
    docker-guard rules --area 비밀
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import dockerfile as dfmod
from . import fix as fixmod
from . import ignore as ignoremod
from . import image as imagemod
from . import report as reportmod
from . import rules as rulesmod
from .audit import audit_context, audit_dockerfile, audit_image, compare
from .model import GuardError


def _looks_like_dockerfile(path: Path) -> bool:
    if path.name.lower().startswith("dockerfile") or path.suffix.lower() in {".dockerfile", ""}:
        try:
            head = path.read_text(encoding="utf-8", errors="replace")[:4000].upper()
        except OSError:
            return False
        return "FROM " in head or "FROM\t" in head
    return False


def _detect(path: Path) -> str:
    if path.is_dir():
        return "context"
    if path.suffix.lower() in {".tar", ".tgz", ".gz"}:
        try:
            import tarfile
            with tarfile.open(path, "r:*") as tar:
                names = set(tar.getnames())
            if "manifest.json" in names or "index.json" in names:
                return "image"
        except Exception:
            pass
    if _looks_like_dockerfile(path):
        return "dockerfile"
    raise GuardError(f"{path} 의 종류를 모르겠습니다 — Dockerfile·폴더·이미지 tar 중 하나를 주세요")


def _audit_for(path: Path, context: Path | None = None, dockerfile_name: str = "Dockerfile"):
    kind = _detect(path)
    if kind == "image":
        img = imagemod.read_image(path)
        return audit_image(img)
    if kind == "context":
        ctx = ignoremod.scan_context(path, dockerfile=dockerfile_name)
        df = None
        candidate = path / dockerfile_name
        if candidate.is_file():
            df = dfmod.parse_file(candidate)
            df.context = ctx
        return audit_dockerfile(df, ctx) if df is not None else audit_context(ctx)
    df = dfmod.parse_file(path)
    if context is not None:
        df.context = ignoremod.scan_context(context)
    return audit_dockerfile(df, df.context)


def cmd_check(args: argparse.Namespace) -> int:
    path = Path(args.path)
    audit = _audit_for(path, Path(args.context) if args.context else None, args.dockerfile)
    if args.json:
        print(reportmod.as_json(audit))
    else:
        print(reportmod.render_audit(audit, severity=args.severity))
        print()
        print(reportmod.LIMITS)
    return 2 if audit.verdict() == "보류" else 0


def cmd_context(args: argparse.Namespace) -> int:
    ctx = ignoremod.scan_context(args.path)
    print(reportmod.render_context(ctx))
    if args.with_suggestions:
        patterns = ignoremod.suggest_patterns(ctx)
        stats = ignoremod.measure_with(ctx, patterns)
        print()
        print(f"후보 .dockerignore {len(patterns)}줄:")
        for pattern in patterns:
            print(f"  {pattern}")
        print(f"적용하면 파일 {stats['files_before']} → {stats['files_after']} · "
              f"{stats['bytes_before'] / 1024:.0f}KB → {stats['bytes_after'] / 1024:.0f}KB · "
              f"비밀 이름 파일 남음 {stats['secrets_left']}개")
    if args.json:
        print(reportmod.as_json(audit_context(ctx)))
    return 2 if audit_context(ctx).verdict() == "보류" else 0


def cmd_dockerfile(args: argparse.Namespace) -> int:
    df = dfmod.parse_file(args.path)
    if args.context:
        df.context = ignoremod.scan_context(args.context)
    print(f"{df.filename()} — escape {df.escape!r} · syntax {df.syntax or '(없음)'}")
    for stage in df.stages:
        print(f"  스테이지 {stage.index} {stage.name} ← {stage.base}"
              + (f" (앞 스테이지 {stage.alias_base})" if stage.alias_base >= 0 else "")
              + (f" · USER {stage.user}" if stage.user else "")
              + (f" · WORKDIR {stage.workdir}" if stage.workdir else ""))
    print()
    for inst in df.instructions:
        args_text = " ".join(inst.args.split())
        print(f"  {inst.line:>4} {inst.keyword:<10} {args_text[:90]}")
        if inst.heredoc:
            print(f"       heredoc {len(inst.heredoc.splitlines())}줄")
    if df.notes:
        print()
        for note in df.notes:
            print(f"· {note}")
    return 0


def cmd_image(args: argparse.Namespace) -> int:
    img = imagemod.read_image(args.path)
    print(reportmod.render_layers(img))
    print()
    print(reportmod.render_image_config(img))
    if args.json:
        print(reportmod.as_json(audit_image(img)))
    return 0


def cmd_fix(args: argparse.Namespace) -> int:
    out = Path(args.out)
    try:
        result = fixmod.apply_file(args.path, out,
                                   only=[x.strip() for x in args.only.split(",")] if args.only else None)
    except GuardError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 1
    print(result.render())
    return 0


def cmd_ignore(args: argparse.Namespace) -> int:
    ctx = ignoremod.scan_context(args.path)
    try:
        stats = fixmod.write_dockerignore(ctx, args.out)
    except GuardError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 1
    print(f"{stats['path']} — 패턴 {len(stats['patterns'])}개")
    for pattern in stats["patterns"]:
        print(f"  {pattern}")
    print(f"파일 {stats['files_before']} → {stats['files_after']} · "
          f"{stats['bytes_before'] / 1024:.0f}KB → {stats['bytes_after'] / 1024:.0f}KB · "
          f"비밀 이름 파일 남음 {stats['secrets_left']}개")
    return 0


def cmd_rules(args: argparse.Namespace) -> int:
    print(reportmod.render_catalog(area=args.area))
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    def load(path: str):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data

    before, after = load(args.before), load(args.after)
    print(f"전 {before['score']}/100 {before['verdict']} → 후 {after['score']}/100 {after['verdict']}")
    for field in ("stages", "base", "final_user", "layers", "size_bytes"):
        if field in before.get("facts", {}) and before["facts"][field] != after.get("facts", {}).get(field):
            print(f"  {field}: {before['facts'][field]} → {after.get('facts', {}).get(field)}")
    gone = {f"{f['rule']}|{f['where']}" for f in after["findings"]}
    new = [f for f in before["findings"] if f"{f['rule']}|{f['where']}" not in gone]
    print(f"사라진 규칙 {len(new)}건")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="docker-guard",
                                     description="빌드하기 전에, 이 이미지가 무엇을 담게 되는지 잰다")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="Dockerfile·폴더·이미지 하나를 검사")
    check.add_argument("path")
    check.add_argument("--context", default="", help="빌드 컨텍스트 폴더")
    check.add_argument("--dockerfile", default="Dockerfile", help="폴더일 때 찾을 파일 이름")
    check.add_argument("--severity", default="info", choices=["block", "warn", "info"])
    check.add_argument("--json", action="store_true")
    check.set_defaults(func=cmd_check)

    ctx = sub.add_parser("context", help="폴더가 데몬으로 무엇을 보내는지")
    ctx.add_argument("path")
    ctx.add_argument("--with-suggestions", action="store_true")
    ctx.add_argument("--json", action="store_true")
    ctx.set_defaults(func=cmd_context)

    df = sub.add_parser("dockerfile", help="Dockerfile 을 읽어 스테이지·지시어를 보여 줌")
    df.add_argument("path")
    df.add_argument("--context", default="")
    df.set_defaults(func=cmd_dockerfile)

    img = sub.add_parser("image", help="이미지 tar 를 읽어 레이어·설정·남은 파일")
    img.add_argument("path")
    img.add_argument("--json", action="store_true")
    img.set_defaults(func=cmd_image)

    fix = sub.add_parser("fix", help="뜻이 안 바뀌는 것만 새 파일에 고침")
    fix.add_argument("path")
    fix.add_argument("--out", required=True)
    fix.add_argument("--only", default="")
    fix.set_defaults(func=cmd_fix)

    ign = sub.add_parser("ignore", help=".dockerignore 후보 만들기")
    ign.add_argument("path")
    ign.add_argument("--out", default=".dockerignore.suggested")
    ign.set_defaults(func=cmd_ignore)

    rules = sub.add_parser("rules", help="규칙 목록")
    rules.add_argument("--area", default="")
    rules.set_defaults(func=cmd_rules)

    cmp_ = sub.add_parser("compare", help="check --json 두 개를 비교")
    cmp_.add_argument("before")
    cmp_.add_argument("after")
    cmp_.set_defaults(func=cmd_compare)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except GuardError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
