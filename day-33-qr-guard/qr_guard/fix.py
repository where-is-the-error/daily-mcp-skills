"""What to change, the print plan, and writing a corrected copy that re-audits itself.

A fix never edits the original file and never changes the payload: the content
that was read from the image is re-encoded black-on-white with a 4-module quiet
zone, an integer pixel scale and (usually) a higher error-correction level, then
the new file is read back and scored.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

from . import audit as audit_mod
from . import encoder as enc
from . import render
from . import rules
from .audit import Audit

# Print guidance (experience rules, clearly labelled as such in reports):
MIN_MODULE_MM_CLOSE = 0.5   # hand-held phone, 10–20 cm
MIN_MODULE_MM_POSTER = 1.0  # posted on a wall, 30–50 cm
SCAN_DISTANCE_FACTOR = 10   # scan distance ≲ 10 × symbol side


@dataclass
class Action:
    rule: str
    severity: str
    manual: bool
    action: str


@dataclass
class FixResult:
    out_path: str
    before_score: int
    after_score: int
    before_verdict: str
    after_verdict: str
    ecc_before: str | None
    ecc_after: str
    version_before: int | None
    version_after: int
    module_px_before: float | None
    module_px_after: float
    payload_preserved: bool
    resolved: list[str] = field(default_factory=list)
    remaining: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


AUTO_RULES = {
    "quiet-zone-missing", "quiet-zone-short", "quiet-zone-uneven", "cropped-symbol",
    "transparent-background", "ecc-l", "ecc-m", "inverted-code", "colored-modules",
    "colored-background", "low-contrast", "contrast-thin", "module-under-3px",
    "module-under-5px", "soft-modules", "finder-damaged", "finder-worn", "timing-broken",
    "alignment-broken", "dark-module-off", "data-balance-off", "format-unreadable",
    "format-brute-recovered", "format-copies-differ", "format-bch-corrected",
    "version-info-bad", "rs-corrected", "own-decode-failed", "no-decoder-reads",
    "decoders-disagree", "probe-fail-clean", "probe-fail-blur", "probe-fail-jpeg",
    "probe-fail-tilt", "probe-fail-washed", "version-too-dense", "payload-near-capacity",
    "no-symbol",
}

RULE_ACTION = {
    "quiet-zone-missing": "사방 4모듈 흰 여백을 넣어 다시 인코딩",
    "quiet-zone-short": "여백을 4모듈로 넓혀 다시 인코딩",
    "quiet-zone-uneven": "여백을 사방 같은 4모듈로 다시 인코딩",
    "cropped-symbol": "여백을 4모듈로 넣어 가장자리에서 떼어 놓기",
    "transparent-background": "흰 불투명 배경으로 합쳐 저장",
    "ecc-l": "정정 수준을 Q(또는 H)로 올려 다시 인코딩",
    "ecc-m": "인쇄·게시용이면 Q/H 로 올려 다시 인코딩",
    "inverted-code": "검정 모듈·흰 배경으로 다시 인코딩",
    "colored-modules": "모듈을 검정으로 다시 인코딩",
    "colored-background": "배경을 흰색으로 다시 인코딩",
    "low-contrast": "검정-흰색으로 다시 인코딩",
    "contrast-thin": "검정-흰색으로 다시 인코딩",
    "module-under-3px": "모듈 배율을 키워(≥8px) 다시 저장",
    "module-under-5px": "모듈 배율을 키워(≥8px) 다시 저장",
    "soft-modules": "정수 배율 원본에서 다시 저장",
    "finder-damaged": "손상 전 원본 내용으로 다시 인코딩",
    "finder-worn": "원본 내용으로 다시 인코딩",
    "timing-broken": "원본 내용으로 다시 인코딩",
    "alignment-broken": "원본 내용으로 다시 인코딩",
    "dark-module-off": "규격대로 다시 인코딩",
    "data-balance-off": "원본 내용으로 다시 인코딩",
    "format-unreadable": "원본 내용으로 다시 인코딩",
    "format-brute-recovered": "원본 내용으로 다시 인코딩",
    "format-copies-differ": "원본 내용으로 다시 인코딩",
    "format-bch-corrected": "원본 내용으로 다시 인코딩",
    "version-info-bad": "원본 내용으로 다시 인코딩",
    "rs-corrected": "정정 수준을 올려 다시 인코딩",
    "own-decode-failed": "원본 내용으로 다시 인코딩",
    "no-decoder-reads": "내용을 읽을 수 없음 — 원본 파일에서 다시 만들어야 함",
    "decoders-disagree": "원본 파일에서 다시 만들어야 함",
    "probe-fail-clean": "모듈을 키우거나 Q/H 로 다시 인코딩",
    "probe-fail-blur": "정정 수준을 Q/H 로 올려 다시 인코딩",
    "probe-fail-jpeg": "모듈을 키우고 Q/H 로 다시 인코딩",
    "probe-fail-tilt": "정정 수준을 Q/H 로 올려 다시 인코딩",
    "probe-fail-washed": "명암비를 높여 다시 인코딩",
    "version-too-dense": "주소·내용을 줄이면 모듈이 커짐 (내용 변경은 사람이)",
    "payload-near-capacity": "정정 수준을 올리거나 내용을 줄임 (내용 변경은 사람이)",
    "no-symbol": "기울기·흐림·여백 문제 — 원본 해상도로 다시 만들어야 함",
    "url-http": "주소를 https 로 바꾸는 것은 사람이 판단 (내용은 그대로 둠)",
    "url-shortener": "최종 주소로 바꿀지 사람이 판단",
    "url-ip-literal": "도메인으로 바꿀지 사람이 판단",
    "url-userinfo": "주소에서 아이디·비밀번호를 빼야 함 — 내용 변경은 사람이",
    "url-punycode": "실제 도메인 확인 후 결정",
    "url-mixed-script": "호스트를 확인하고 다시 만들어야 함 — 내용 변경은 사람이",
    "exposure-otp-secret": "즉시 삭제·재발급 — 이 코드를 게시하면 안 됨",
    "exposure-wifi-password": "게시 대상을 손님용 WiFi 로 바꿀지 사람이 판단",
    "exposure-personal-contact": "공개할 연락처만 남길지 사람이 판단",
    "exposure-email-address": "공개용 주소인지 사람이 확인",
    "exposure-phone-number": "공개용 번호인지 사람이 확인",
    "exposure-geo-position": "공개해도 되는 위치인지 사람이 확인",
}


def fix_plan(a: Audit) -> list[Action]:
    """Rules that fired → what to do, with automatic items first."""
    actions: list[Action] = []
    for f in sorted(a.findings, key=lambda x: (rules.BLOCK, rules.WARN, rules.INFO).index(x.severity)):
        manual = f.id not in AUTO_RULES
        text = RULE_ACTION.get(f.id, f.rule.advice)
        actions.append(Action(rule=f.id, severity=f.severity, manual=manual, action=text))
    return actions


def print_plan(audit: Audit, width_mm: float | None = None, dpi: int = 300) -> dict:
    """Print size and scan distance from the measured module size."""
    g = audit.reader.geometry
    out: dict = {"dpi": dpi, "measured": g.found}
    if not g.found or g.module_px is None or g.n_modules is None:
        out["notes"] = ["기호를 읽지 못해 인쇄 계획을 계산할 수 없습니다"]
        return out
    n = g.n_modules
    quiet = 4
    total_modules = n + quiet * 2
    module_px = g.module_px
    out.update({"n_modules": n, "version": g.version, "module_px": round(module_px, 3),
                "total_modules_with_quiet": total_modules})
    out["native_side_mm_at_dpi"] = round(audit.reader.width / dpi * 25.4, 1)
    out["native_module_mm_at_dpi"] = round(module_px / dpi * 25.4, 2)
    out["min_side_mm_close"] = round(total_modules * MIN_MODULE_MM_CLOSE, 1)
    out["min_side_mm_poster"] = round(total_modules * MIN_MODULE_MM_POSTER, 1)
    readable = []
    if width_mm is not None:
        if width_mm <= 0:
            raise ValueError("인쇄 폭(mm)은 양수여야 합니다")
        module_mm = width_mm / total_modules
        side_mm = width_mm
        out["width_mm"] = width_mm
        out["module_mm"] = round(module_mm, 3)
        out["scan_distance_cm"] = round(side_mm / 10 * SCAN_DISTANCE_FACTOR, 1)
        if module_mm >= MIN_MODULE_MM_CLOSE:
            readable.append("close")
        if module_mm >= MIN_MODULE_MM_POSTER:
            readable.append("poster")
    out["readable"] = readable
    out["notes"] = [
        "경험칙: 모듈 ≥ 0.5mm 이면 손에 든 폰(10~20cm), ≥ 1mm 이면 벽면 게시(30~50cm)",
        f"스캔 거리 추정 ≈ 코드 한 변 × {SCAN_DISTANCE_FACTOR}",
        "인쇄소 DPI·용지·잉크에 따라 달라질 수 있는 추정값입니다",
    ]
    return out


def _choose_ecc(before: str | None) -> str:
    if before == "H":
        return "H"
    if before in ("Q", None):
        return "Q"
    return "Q"


def write_fixed_image(source: Audit | str | Path, out_path: str | Path, *,
                      ecc: str | None = None, scale: int | None = None, border: int = 4,
                      min_scale: int = 8) -> FixResult:
    """Re-encode the payload that was read into a fresh PNG and audit it again.

    Refuses to overwrite the source file. The payload is taken from what the
    decoders read (audit.decoded_text); if nothing could be read there is
    nothing to fix.
    """
    audit = source if isinstance(source, Audit) else audit_mod.audit_image(source)
    src_path = audit.reader.path
    out = Path(out_path).expanduser().resolve()
    if src_path is not None and out == Path(src_path).resolve():
        raise ValueError("원본 파일은 덮어쓰지 않습니다 — 다른 이름으로 저장하세요")
    if out.exists() and out.is_dir():
        raise ValueError(f"{out} 는 폴더입니다")
    text = audit.decoded_text()
    if text is None:
        raise ValueError("내용을 읽지 못해 다시 인코딩할 수 없습니다 — 원본 파일이 필요합니다")
    f = audit.reader.format
    before_ecc = f.level if f is not None else None
    target_ecc = ecc or _choose_ecc(before_ecc)
    if target_ecc not in ("L", "M", "Q", "H"):
        raise ValueError("ecc 는 L/M/Q/H 중 하나여야 합니다")
    # Never lower the error-correction level of the original.
    order = "LMQH"
    if before_ecc and order.index(target_ecc) < order.index(before_ecc):
        target_ecc = before_ecc
    symbol = enc.encode(text, ecc=target_ecc)
    before_px = audit.reader.geometry.module_px or 0.0
    if scale is None:
        scale = int(max(min_scale, math.ceil(before_px) if before_px else min_scale))
    if not 1 <= scale <= 64:
        raise ValueError("scale 은 1~64 정수여야 합니다")
    img = render.matrix_to_image(symbol.matrix, scale=scale, border=border,
                                 dark=(0, 0, 0), light=(255, 255, 255))
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, "PNG")
    after = audit_mod.audit_image(out)
    after_text = after.decoded_text()
    preserved = after_text == text
    if not preserved:
        raise RuntimeError(
            f"다시 만든 파일이 같은 내용을 읽지 못했습니다 (원문 {text!r} / 읽힌 값 {after_text!r})")
    before_ids = set(audit.rules_hit)
    after_ids = set(after.rules_hit)
    return FixResult(
        out_path=str(out), before_score=audit.score, after_score=after.score,
        before_verdict=audit.verdict, after_verdict=after.verdict,
        ecc_before=before_ecc, ecc_after=symbol.ecc, version_before=audit.reader.geometry.version,
        version_after=symbol.version, module_px_before=audit.reader.geometry.module_px,
        module_px_after=after.reader.geometry.module_px or 0.0,
        payload_preserved=preserved,
        resolved=sorted(before_ids - after_ids), remaining=sorted(after_ids),
        notes=[f"새 파일 {out.name} · {symbol.size}×{symbol.size} 모듈 · {scale}px/모듈 · "
               f"{symbol.size + border * 2}모듈 한 변 · PNG {out.stat().st_size}바이트"],
    )


def compare_audits(before: Audit, after: Audit) -> dict:
    """Rule-level before/after diff for the same payload in two images."""
    b_ids = set(before.rules_hit)
    a_ids = set(after.rules_hit)

    def _meas(a: Audit) -> dict:
        g = a.reader.geometry
        c = a.reader.contrast
        f = a.reader.format
        return {"score": a.score, "verdict": a.verdict, "modules": g.n_modules, "version": g.version,
                "module_px": None if g.module_px is None else round(g.module_px, 2),
                "quiet_min": None if not g.quiet_modules else min(g.quiet_modules.values()),
                "contrast": None if c is None else c.ratio, "ecc": None if f is None else f.level,
                "payload": a.decoded_text()}

    return {"before": _meas(before), "after": _meas(after), "resolved": sorted(b_ids - a_ids),
            "new": sorted(a_ids - b_ids), "same_payload": before.decoded_text() == after.decoded_text()}
