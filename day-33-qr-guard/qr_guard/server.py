"""MCP 배선 — 스무 개 툴. 이미지는 읽기만 하고, 고친 결과는 새 파일로 쓴다.

    python -m qr_guard.server

    {"mcpServers": {"qr-guard": {
      "command": "python", "args": ["-m", "qr_guard.server"],
      "env": {"QR_GUARD_DIR": "/path/to/images"}}}}

`QR_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않는다.
"""

from __future__ import annotations

import functools
import json
import os
from pathlib import Path

from PIL import Image

from . import audit as audit_mod
from . import encoder as enc
from . import fix as fix_mod
from . import render
from . import report
from . import rules as rules_mod
from .payload import analyze_payload, build_payload

try:
    from mcp.server.mcpserver import MCPServer
except Exception as exc:  # pragma: no cover - only when mcp is missing
    raise SystemExit("mcp 패키지가 필요합니다: pip install 'mcp>=2.3,<3'") from exc

mcp = MCPServer(
    name="qr-guard",
    title="qr-guard",
    version="0.1.0",
    instructions=(
        "QR 코드를 인쇄·게시하기 전에 읽습니다. open_image 로 이미지 파일을, open_payload 로 내용 "
        "문자열 하나를 열고 audit_image 로 점수·판정(통과/주의/보류)을 봅니다. geometry_report·"
        "format_report·contrast_report·payload_report·decode_report·exposure_report·probe_report "
        "는 영역별 측정입니다. print_plan 은 인쇄 크기와 스캔 거리를, fix_plan 은 자동으로 고칠 것과 "
        "사람이 판단할 것을 나눕니다. write_fixed_image 는 읽은 내용 그대로 새 PNG 를 만들어 스스로 "
        "다시 재고(원본 덮어쓰기 거부), make_qr 은 build_payload 의 구조화 파라미터(url·wifi·vcard·"
        "email·tel·sms·geo)로 새 코드를 만듭니다. 판정하지 못한 것은 통과로 바꾸지 않습니다."
    ),
)

_STATE: dict[str, audit_mod.Audit] = {}


def safe(fn):
    @functools.wraps(fn)
    def inner(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ValueError, FileNotFoundError, KeyError, OSError, json.JSONDecodeError) as exc:
            return f"오류: {exc}"
    return inner


def _root() -> Path | None:
    root = os.environ.get("QR_GUARD_DIR")
    return Path(root).expanduser().resolve() if root else None


def _inside(path: Path) -> Path:
    root = _root()
    candidate = path.expanduser()
    if root and not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    if root:
        try:
            resolved.relative_to(root)
        except ValueError:
            raise ValueError(f"{path} 는 QR_GUARD_DIR 밖입니다")
    return resolved


def _resolve_read(path: str) -> Path:
    resolved = _inside(Path(path))
    if not resolved.exists():
        raise FileNotFoundError(str(resolved))
    if resolved.is_dir():
        raise ValueError(f"{path} 는 폴더입니다 — 파일을 주세요")
    return resolved


def _resolve_write(path: str) -> Path:
    resolved = _inside(Path(path))
    if resolved.exists() and resolved.is_dir():
        raise ValueError(f"{path} 는 폴더입니다")
    if resolved.suffix.lower() != ".png":
        raise ValueError("출력은 .png 로 주세요")
    return resolved


def _ws(session: str = "default") -> audit_mod.Audit:
    if session not in _STATE:
        raise ValueError("먼저 open_image 또는 open_payload 로 엽니다")
    return _STATE[session]


@mcp.tool()
@safe
def open_image(path: str, session: str = "default") -> str:
    """QR 이미지 한 장을 연다 — 판독·격자·내용 요약(카메라 시험 포함)."""
    resolved = _resolve_read(path)
    audit = audit_mod.audit_image(resolved)
    _STATE[session] = audit
    lines = [f"열었습니다 — {resolved.name}", report.header(audit), report.summary(audit), ""]
    lines.append(report.payload_text(audit))
    if audit.findings:
        lines.append("")
        lines.append(report.findings(audit, limit=4))
    return "\n".join(lines)


@mcp.tool()
@safe
def open_payload(text: str, session: str = "default") -> str:
    """QR 내용 문자열 하나만 열어 주소·노출 위험을 본다 (이미지 없이)."""
    audit = audit_mod.audit_text(text)
    _STATE[session] = audit
    return "\n".join([report.summary(audit), "", report.payload_text(audit), "",
                      report.findings(audit, limit=8)])


@mcp.tool()
@safe
def image_report(session: str = "default") -> str:
    """연 이미지의 요약 — 점수·판정·영역별 개수·툴 사용 안내."""
    audit = _ws(session)
    return "\n".join([report.header(audit), report.summary(audit), "", report.group_table(audit)])


@mcp.tool()
@safe
def audit_image(limit: int = 6, session: str = "default") -> str:
    """점수·판정과 걸린 규칙(측정값·할 일), 그리고 한계."""
    audit = _ws(session)
    return "\n".join([report.summary(audit), "", report.findings(audit, limit=limit), "",
                      report.LIMITS])


@mcp.tool()
@safe
def geometry_report(session: str = "default") -> str:
    """격자·찾기 패턴·타이밍·조용한 칸·모듈 크기·번짐."""
    return report.geometry_text(_ws(session))


@mcp.tool()
@safe
def format_report(session: str = "default") -> str:
    """정정 수준·마스크·형식 정보 두 복사본·버전 정보·정원 사용률."""
    return report.format_text(_ws(session))


@mcp.tool()
@safe
def contrast_report(session: str = "default") -> str:
    """명암비·전경/배경 색·반전·채도·투명 배경."""
    return report.contrast_text(_ws(session))


@mcp.tool()
@safe
def payload_report(session: str = "default") -> str:
    """읽힌 내용과 종류·필드(비밀번호 같은 비밀 값은 싣지 않음)."""
    return report.payload_text(_ws(session))


@mcp.tool()
@safe
def decode_report(session: str = "default") -> str:
    """디코더별(격자 판독·OpenCV·zxing·zbar)로 읽힌 내용과 일치 여부."""
    return report.decode_text(_ws(session))


@mcp.tool()
@safe
def exposure_report(limit: int = 8, session: str = "default") -> str:
    """누구나 스캔해 알게 되는 것 — 주소 위험과 민감 정보."""
    audit = _ws(session)
    return report.findings(audit, groups=["payload", "exposure"], limit=limit)


@mcp.tool()
@safe
def probe_report(session: str = "default") -> str:
    """카메라 시험 — 축소·흐림·JPEG·기울기·저대비에서 어느 디코더가 읽는가."""
    return report.probe_text(_ws(session))


@mcp.tool()
@safe
def print_plan(width_mm: float = 0, session: str = "default") -> str:
    """인쇄 크기·모듈 mm·스캔 거리 계획. width_mm 를 주면 그 폭 기준."""
    audit = _ws(session)
    return report.print_text(audit, width_mm=width_mm if width_mm > 0 else None)


@mcp.tool()
@safe
def fix_plan(session: str = "default") -> str:
    """걸린 규칙 → 할 일. 자동으로 고칠 수 있는 것과 사람이 판단할 것을 나눈다."""
    return report.fix_actions_text(_ws(session))


@mcp.tool()
@safe
def write_fixed_image(output: str, ecc: str = "", scale: int = 0, border: int = 4,
                      session: str = "default") -> str:
    """읽은 내용 그대로 새 PNG 를 만들어 다시 잰다. 원본 덮어쓰기 거부."""
    audit = _ws(session)
    out = _resolve_write(output)
    result = fix_mod.write_fixed_image(audit, out, ecc=ecc or None, scale=scale or None, border=border)
    return "\n".join([report.fix_result_text(result), "", report.LIMITS])


@mcp.tool()
@safe
def build_payload_tool(kind: str, params_json: str = "{}") -> str:
    """구조화 파라미터로 내용 문자열을 만든다 — kind: url·text·wifi·vcard·email·tel·sms·geo."""
    payload = build_payload(kind, json.loads(params_json or "{}"))
    info = analyze_payload(payload)
    risks = ", ".join(info.url_risks + info.exposures) or "없음"
    return f"내용: {payload}\n종류 {info.kind} · {info.byte_len}바이트 · 위험/노출: {risks}"


@mcp.tool()
@safe
def make_qr(output: str, payload: str = "", kind: str = "", params_json: str = "{}",
            ecc: str = "Q", scale: int = 8, border: int = 4, session: str = "default") -> str:
    """QR PNG 를 새로 만든다(payload 또는 kind+params_json). 만든 파일을 곧바로 다시 잰다."""
    out = _resolve_write(output)
    text = payload or (build_payload(kind, json.loads(params_json or "{}")) if kind else "")
    if not text:
        raise ValueError("payload 또는 kind/params_json 이 필요합니다")
    symbol = enc.encode(text, ecc=ecc)
    render.save_png(symbol, out, scale=scale, border=border)
    audit = audit_mod.audit_image(out)
    _STATE[session] = audit
    return "\n".join([
        f"만든 파일 {out} · 버전 {symbol.version} · {symbol.size}×{symbol.size} 모듈 · {symbol.ecc} · 마스크 {symbol.mask}",
        report.summary(audit), "", report.findings(audit, limit=6), "", report.LIMITS])


@mcp.tool()
@safe
def compare_images(before_path: str, after_path: str) -> str:
    """두 이미지를 같은 잣대로 비교 — 점수·모듈·명암비·해결된 규칙·내용 동일."""
    before = audit_mod.audit_image(_resolve_read(before_path), probe=False)
    after = audit_mod.audit_image(_resolve_read(after_path), probe=False)
    return report.compare_text(fix_mod.compare_audits(before, after))


@mcp.tool()
@safe
def rule_catalog(group: str = "") -> str:
    """규칙 목록. group: geometry·quiet·format·contrast·print·payload·exposure·decode·probe."""
    rows = [f"{r.severity:<5} {r.group:<9} {r.id:<26} {r.title}" for r in rules_mod.by_group(group or None)]
    rows.append(f"\n규칙 {len(rules_mod.RULES)}개 · "
                + " · ".join(f"{g} {len(rules_mod.by_group(g))}" for g in rules_mod.GROUPS))
    return "\n".join(rows)


@mcp.tool()
@safe
def explain_rule(rule: str) -> str:
    """규칙 하나의 뜻·괜찮은 조건·할 일."""
    r = rules_mod.BY_ID.get(rule)
    if r is None:
        raise ValueError(f"그런 규칙이 없습니다: {rule}")
    return (f"[{r.id}] {r.title}\n영역 {r.group} · 심각도 {r.severity}\n"
            f"괜찮은 조건: {r.fine_when}\n할 일: {r.advice}")


@mcp.tool()
@safe
def overview(session: str = "default") -> str:
    """이 서버가 무엇을 하고 무엇을 하지 않는지 (열린 이미지가 있으면 요약도)."""
    text = overview_text()
    if session in _STATE:
        a = _STATE[session]
        text += "\n\n" + report.header(a) + "\n" + report.summary(a)
    return text


def overview_text() -> str:
    c = {s: sum(1 for r in rules_mod.RULES if r.severity == s) for s in ("block", "warn", "info")}
    return (
        "qr-guard — QR 코드를 인쇄·게시하기 전에 '실제로 찍히는지, 무엇이 보이는지'를 재는 MCP.\n"
        f"규칙 {len(rules_mod.RULES)}종({len(rules_mod.GROUPS)}영역: 막음 {c['block']}·주의 {c['warn']}·참고 {c['info']}) · 툴 20개 · "
        "QR 인코더·디코더·Reed–Solomon 을 직접 구현(numpy·Pillow 외 QR 라이브러리 없음).\n"
        "점수: 막음 -25 · 주의 -8 · 참고 0 · 판정: 막음이 있으면 보류. 읽지 못한 것은 통과가 아니다.\n"
        "고치기는 읽은 내용을 그대로 검정-흰색·여백 4모듈·정수 배율·Q/H 로 다시 인코딩해 새 파일로 쓰고 다시 잽니다.\n"
        "한계: 정지 이미지 한 장, 카메라 시험은 결정적 열화로 흉내 낸 것, 인쇄·스캔 거리는 경험칙 추정, "
        "URL 실제 목적지·도메인 평판은 판정하지 않습니다."
    )


def main() -> int:
    mcp.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
