"""보고서 — 화면에 그대로 붙일 수 있는 글. 숫자는 재서 넣는다."""

from __future__ import annotations

import json

from . import ignore as ignoremod
from . import rules as rulesmod
from .audit import Audit, Comparison
from .model import Context, Dockerfile, Image

SEV_LABEL = {"block": "막음", "warn": "주의", "info": "참고"}
SEV_MARK = {"block": "■", "warn": "▲", "info": "·"}

LIMITS = """이 도구가 하지 않는 것
  · 빌드하지 않습니다 — 이미지를 만들지 않고, Docker 데몬도 부르지 않습니다(파일만 읽습니다).
  · 이미지 안쪽을 실행해 보지 않습니다 — 파일 목록과 설정만 봅니다.
  · 비밀값이 진짜 유효한지 확인하지 않습니다 — 모양만 봅니다. 값은 출력하지 않습니다.
  · 베이스 이미지의 실제 내용·취약점을 모릅니다(그건 스캐너의 일입니다).
  · 태그가 지금 어느 다이제스트인지 네트워크로 확인하지 않습니다.
  · .dockerignore 의 뜻은 Docker 문서의 규칙대로 구현했지만, BuildKit 의 일부 예외
    (원격 컨텍스트·named context)는 다루지 않습니다.
"""


def header(audit: Audit) -> str:
    facts = audit.facts
    if audit.kind == "image":
        img = audit.image
        assert img is not None
        bits = [f"{audit.name} — 이미지({img.format})"]
        if img.tags:
            bits.append(img.tags[0])
        bits += [f"레이어 {facts['layers']}", f"{float(facts['size_bytes']) / 1048576:.1f}MB",
                 f"파일 {facts['files']}", f"User {facts['user']}"]
        return " · ".join(bits)
    if audit.kind == "context":
        ctx = audit.context
        assert ctx is not None
        bits = [f"{audit.name} — 빌드 컨텍스트",
                f"파일 {facts['sent_files']}개", f"{facts['sent_bytes'] / 1024:.0f}KB 전송",
                f"패턴 {facts['patterns']}개" + ("" if ctx.ignore_file else " (.dockerignore 없음)")]
        return " · ".join(bits)
    df = audit.dockerfile
    assert df is not None
    bits = [f"{audit.name} — Dockerfile",
            f"스테이지 {facts['stages']}", f"지시어 {facts['instructions']}",
            f"RUN {facts['runs']}", f"COPY/ADD {facts['copies']}",
            f"베이스 {facts['base']}", f"마지막 USER {facts['final_user']}"]
    if facts.get("context_files") is not None:
        bits.append(f"컨텍스트 파일 {facts['context_files']}개 / "
                    f"{float(facts['context_bytes']) / 1024:.0f}KB")
    return " · ".join(bits)


def render_audit(audit: Audit, severity: str = "info", limit: int = 40) -> str:
    counts = audit.counts()
    lines = [header(audit), ""]
    lines.append(f"점수 {audit.score()}/100 · 판정 {audit.verdict()} · 규칙 {audit.rules_checked}종 확인")
    lines.append(f"막음 {counts['block']} · 주의 {counts['warn']} · 참고 {counts['info']}")
    if audit.by_area():
        lines.append("영역: " + " · ".join(f"{area} {n}" for area, n in audit.by_area()))
    lines.append("")
    picked = [f for f in audit.findings
              if severity == "info" or SEVERITY_ORDER[f.severity] <= SEVERITY_ORDER[severity]]
    if not picked:
        lines.append("걸린 규칙이 없습니다.")
    for item in picked[:limit]:
        lines.append(f"{SEV_MARK[item.severity]} {item.rule.id} — {item.rule.title}")
        where = item.where + (f" · 줄 {item.line}" if item.line else "")
        detail = f" · {item.detail}" if item.detail else ""
        lines.append(f"    {where}{detail}")
        if item.sample:
            lines.append(f"    | {item.sample}")
        if item.severity in {"block", "warn"}:
            lines.append(f"    고치기: {item.rule.fix}")
    if len(picked) > limit:
        lines.append(f"… 그 밖에 {len(picked) - limit}건")
    return "\n".join(lines)


SEVERITY_ORDER = {"block": 0, "warn": 1, "info": 2}


def render_findings(audit: Audit) -> str:
    if not audit.findings:
        return f"{audit.name} — 걸린 규칙이 없습니다 (점수 {audit.score()}, 판정 {audit.verdict()})"
    lines = [header(audit), f"걸린 규칙 {len(audit.findings)}건", ""]
    for item in sorted(audit.findings, key=lambda f: (SEVERITY_ORDER[f.severity], f.rule.area, f.line)):
        lines.append(f"{SEV_MARK[item.severity]} {item.rule.id} — {item.rule.title}")
        lines.append(f"    {item.where}" + (f" · 줄 {item.line}" if item.line else "")
                     + (f" · {item.detail}" if item.detail else ""))
        if item.sample:
            lines.append(f"    | {item.sample}")
    return "\n".join(lines)


def render_context(ctx: Context) -> str:
    import collections
    lines = [f"{ctx.filename()} — 빌드 컨텍스트 {ctx.root}",
             f"파일 {sum(1 for e in ctx.sent if not e.is_dir)}개 · "
             f"{ctx.sent_bytes / 1024:.1f}KB 를 데몬으로 보냅니다"
             + (f" (전체 항목 {len(ctx.entries)}개)" if ctx.entries else ""),
             f".dockerignore {ctx.ignore_file or '(없음)'} · 패턴 {len(ctx.patterns)}개"]
    if ctx.ignore_file:
        lines.append("  " + " · ".join(ctx.patterns[:8]) + (" …" if len(ctx.patterns) > 8 else ""))
    biggest = sorted((e for e in ctx.sent if not e.is_dir), key=lambda e: -e.size)[:8]
    if biggest:
        lines += ["", "가장 큰 파일 (보내지는 것)"]
        for item in biggest:
            lines.append(f"  {_bytes(item.size):>9}  {item.path}")
    secrets = ignoremod.secret_entries(ctx)
    if secrets:
        lines += ["", f"비밀 이름 파일 {len(secrets)}개 — 보내집니다"]
        for item, label in secrets[:10]:
            lines.append(f"  {_bytes(item.size):>9}  {item.path}  ({label})")
    noise = ignoremod.noise_entries(ctx)
    if noise:
        lines += ["", f"빌드 부산물 {len(noise)}개 — 보내집니다 "
                      f"({_bytes(sum(i.size for i in noise))})"]
        folders = collections.Counter()
        for item in noise:
            for part in item.path.split("/"):
                if part in ignoremod.NOISE_DIRS:
                    folders[part] += 1
        lines.append("  " + " · ".join(f"{name} {count}개" for name, count in folders.most_common(6)))
    if ctx.notes:
        lines += ["", *[f"· {note}" for note in ctx.notes[:6]]]
    return "\n".join(lines)


def render_layers(img: Image) -> str:
    lines = [f"{img.filename()} — 레이어 {len(img.layers)}개 · {_bytes(img.total_size)} (압축/저장 크기)",
             f"User {img.user or '(비어 있음=root)'} · Workdir {img.workdir or '/'} · "
             f"Env {len(img.env)}개 · Cmd {img.cmd or '(없음)'}",
             f"다이제스트 대조 {img.digest_matched}/{img.digest_checked}"
             + (" — 일치" if img.digest_ok else (" — 불일치" if img.digest_ok is False else " — 확인하지 못함")),
             ""]
    for layer in img.layers:
        created = " ".join(layer.created_by.split())[:70]
        lines.append(f"  [{layer.index:>2}] {_bytes(layer.size):>9} · 파일 {len(layer.files):>5}개 · {created}")
    final = img.final_files()
    dead = []
    for path, copies in img.all_blobs().items():
        if path not in final:
            dead.append((path, copies[-1].size, [c.layer for c in copies]))
    if dead:
        lines += ["", f"지웠지만 레이어에 남은 파일 {len(dead)}개 (앞 레이어에서 꺼낼 수 있습니다)"]
        for path, size, layers in sorted(dead, key=lambda row: -row[1])[:12]:
            lines.append(f"  {_bytes(size):>9}  {path}  (레이어 {', '.join(map(str, layers))})")
    return "\n".join(lines)


def render_image_config(img: Image) -> str:
    lines = [f"{img.filename()} — 설정",
             f"  User       {img.user or '(비어 있음=root)'}",
             f"  Workdir    {img.workdir or '/'}",
             f"  Entrypoint {img.entrypoint or '(없음)'}",
             f"  Cmd        {img.cmd or '(없음)'}",
             f"  Exposed    {', '.join(img.exposed) or '(없음)'}",
             f"  Labels     {', '.join(f'{k}={v}' for k, v in list(img.labels.items())[:4]) or '(없음)'}"]
    if img.env:
        lines.append(f"  Env        {len(img.env)}개")
        for name, value in list(img.env.items())[:20]:
            flag = ""
            from . import secrets as secretsmod
            if secretsmod.looks_secret_name(name) and not secretsmod.is_placeholder(value):
                flag = f"  ← 값 있음({len(value)}자)"
            lines.append(f"    {name}={'(값 숨김)' if flag else value}{flag}")
    return "\n".join(lines)


def render_secrets(audit: Audit) -> str:
    wanted = [f for f in audit.findings
              if any(key in f.rule.id for key in ("secret", "credential", "auth-header",
                                                   "url-credentials"))]
    if not wanted:
        return f"{audit.name} — 비밀처럼 보이는 것이 없습니다 (값은 출력하지 않습니다)"
    lines = [f"{audit.name} — 비밀 후보 {len(wanted)}건 (값은 출력하지 않습니다)", ""]
    for item in wanted:
        lines.append(f"{SEV_MARK[item.severity]} {item.rule.id} — {item.detail or item.where}")
        if item.line:
            lines.append(f"    줄 {item.line}")
    return "\n".join(lines)


def render_catalog(area: str = "") -> str:
    areas = [area] if area else rulesmod.AREAS
    lines = [f"규칙 {len(rulesmod.CATALOG)}종 — 영역 {len(rulesmod.AREAS)}개", ""]
    for name in areas:
        rules = [r for r in rulesmod.CATALOG if r.area == name]
        if not rules:
            continue
        lines.append(f"■ {name} ({len(rules)}종)")
        for rule in rules:
            mark = SEV_MARK[rule.severity]
            lines.append(f"  {mark} {rule.id} — {rule.title}")
            lines.append(f"      왜: {rule.why}")
            lines.append(f"      고치기: {rule.fix}" + ("  [자동]" if rule.auto else ""))
        lines.append("")
    return "\n".join(lines)


def render_rule(rule) -> str:
    lines = [f"{SEV_MARK[rule.severity]} {rule.id} — {rule.title}",
             f"등급 {SEV_LABEL[rule.severity]} · 영역 {rule.area}"
             + (" · 자동 수정 가능" if rule.auto else " · 사람이 판단"),
             "", f"왜: {rule.why}", f"고치기: {rule.fix}"]
    if rule.source:
        lines.append(f"참고: {rule.source}")
    return "\n".join(lines)


def render_compare(comparison: Comparison) -> str:
    return comparison.render()


def as_json(audit: Audit) -> str:
    payload = {
        "target": audit.name,
        "kind": audit.kind,
        "score": audit.score(),
        "verdict": audit.verdict(),
        "counts": audit.counts(),
        "facts": {key: value for key, value in audit.facts.items()},
        "findings": [
            {"rule": f.rule.id, "severity": f.severity, "area": f.rule.area,
             "where": f.where, "line": f.line, "detail": f.detail}
            for f in audit.findings
        ],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _bytes(value: float) -> str:
    size = float(value)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f}{unit}" if unit == "B" else f"{size:.1f}{unit}"
        size /= 1024
    return f"{size:.1f}GB"
