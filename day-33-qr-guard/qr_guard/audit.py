"""Run the measurements, apply the rule book, and turn them into a score and verdict."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path

from PIL import Image

from . import probe as probe_mod
from . import reader, rules
from .payload import PayloadInfo, analyze_payload


@dataclass
class Finding:
    rule: rules.Rule
    evidence: str = ""

    @property
    def id(self) -> str:
        return self.rule.id

    @property
    def severity(self) -> str:
        return self.rule.severity

    @property
    def group(self) -> str:
        return self.rule.group

    def as_dict(self) -> dict:
        return {"id": self.rule.id, "group": self.rule.group, "severity": self.rule.severity,
                "title": self.rule.title, "evidence": self.evidence, "advice": self.rule.advice}


@dataclass
class Audit:
    reader: reader.ReaderResult
    payload: PayloadInfo | None
    probe: probe_mod.ProbeResult | None
    findings: list[Finding] = field(default_factory=list)
    score: int = 100
    verdict: str = "pass"

    @property
    def rules_hit(self) -> list[str]:
        return [f.id for f in self.findings]

    def by_rule(self, rule_id: str) -> list[Finding]:
        return [f for f in self.findings if f.id == rule_id]

    def by_severity(self, severity: str) -> list[Finding]:
        return [f for f in self.findings if f.severity == severity]

    def by_group(self, group: str) -> list[Finding]:
        return [f for f in self.findings if f.group == group]

    def has(self, rule_id: str) -> bool:
        return any(f.id == rule_id for f in self.findings)

    def counts(self) -> dict[str, int]:
        return {sev: len(self.by_severity(sev)) for sev in (rules.BLOCK, rules.WARN, rules.INFO)}

    def decoded_text(self) -> str | None:
        d = self.reader.decode
        return next((t for t in (d.text, d.opencv_text, d.zxing_text, d.zbar_text) if t is not None), None)


def _fmt_num(v, digits=2) -> str:
    return "?" if v is None else f"{v:.{digits}f}".rstrip("0").rstrip(".")


def evidence_for(a: Audit, rule: rules.Rule) -> str:
    """One line of measured facts behind a rule hit (empty when nothing concrete)."""
    rid = rule.id
    g = a.reader.geometry
    f = a.reader.format
    c = a.reader.contrast
    d = a.reader.decode
    p = a.payload
    if rid == "no-symbol":
        return "격자 사각형 없음 · 기울어짐/흐림/여백 없음 가능"
    if rid in ("finder-damaged", "finder-worn") and g.finder:
        return "찾기 패턴 일치 " + " / ".join(f"{s * 100:.0f}%" for s in g.finder)
    if rid == "timing-broken":
        return f"타이밍 일치 {_fmt_num((g.timing or 0) * 100, 1)}%"
    if rid == "alignment-broken":
        return f"정렬 패턴 일치 {_fmt_num((g.alignment or 0) * 100, 1)}%"
    if rid == "version-too-dense":
        return f"버전 {g.version} · 한 변 {g.n_modules}모듈"
    if rid == "grid-tilted":
        return f"사각형 기울기 {_fmt_num(g.rotated_deg, 1)}° · {g.method}"
    if rid == "soft-modules":
        return f"모듈 안쪽 번짐 {_fmt_num(g.softness, 3)} (기준 0.12)"
    if rid == "cropped-symbol":
        return "여백 0 변: " + ", ".join(g.cropped)
    if rid == "dark-module-off":
        return "고정 어두운 모듈이 밝게 읽힘"
    if rid == "data-balance-off":
        return f"데이터 영역 검은 모듈 {_fmt_num((g.data_dark_ratio or 0) * 100, 1)}%"
    if rid in ("quiet-zone-missing", "quiet-zone-short", "quiet-zone-uneven") and g.quiet_modules:
        q = g.quiet_modules
        return (f"여백(모듈) 좌 {_fmt_num(q['left'], 1)} · 상 {_fmt_num(q['top'], 1)} · "
                f"우 {_fmt_num(q['right'], 1)} · 하 {_fmt_num(q['bottom'], 1)}")
    if rid == "transparent-background":
        return "가장자리 알파 < 128"
    if rid == "format-unreadable":
        return f"복사본1 BCH 거리 {f.dist1 if f else '?'} · 복사본2 {f.dist2 if f else '?'}"
    if rid == "format-brute-recovered":
        return f"32조합 중 {f.level}/{f.mask} 로 겨우 읽음" if f else ""
    if rid == "format-copies-differ" and f:
        return f"복사본1 {f.word1:#06x} · 복사본2 {f.word2:#06x}"
    if rid == "format-bch-corrected" and f:
        return f"BCH 거리 복사본1 {f.dist1} · 복사본2 {f.dist2}"
    if rid == "ecc-l":
        return f"정정 수준 L · 버전 {g.version} · 한 변 {g.n_modules}모듈"
    if rid == "ecc-m":
        return f"정정 수준 M · 버전 {g.version} · 한 변 {g.n_modules}모듈"
    if rid == "version-info-bad":
        return "버전 정보 블록 불일치"
    if rid == "payload-near-capacity":
        return f"데이터 정원의 {_fmt_num(d.used_capacity * 100, 1)}% 사용"
    if rid in ("low-contrast", "contrast-thin") and c:
        return f"명암비 {_fmt_num(c.ratio, 2)}:1 · 전경 RGB{c.dark_rgb} · 배경 RGB{c.light_rgb}"
    if rid == "inverted-code" and c:
        return f"모듈 밝기 {_fmt_num(c.dark_lum, 3)} > 배경 {_fmt_num(c.light_lum, 3)}"
    if rid == "colored-modules" and c:
        return f"모듈 채도 {_fmt_num(c.dark_saturation, 2)} · RGB{c.dark_rgb}"
    if rid == "colored-background" and c:
        return f"배경 채도 {_fmt_num(c.light_saturation, 2)} · RGB{c.light_rgb}"
    if rid in ("module-under-3px", "module-under-5px"):
        return f"모듈 {_fmt_num(g.module_px, 2)}px · 한 변 {g.n_modules}모듈"
    if rid == "payload-too-long" and p:
        return f"{p.byte_len}바이트 · {p.kind}"
    if rid == "payload-control-chars" and p:
        return f"{p.byte_len}바이트 안에 제어 문자"
    if rid == "plain-text-payload" and p:
        return f"글자 {p.char_len}자 · {p.raw[:30]!r}"
    if p is not None and (rid.startswith("url-") or rid == "malformed-url" or rid == "exposure-contact-in-url"):
        facts = p.url_facts
        host = facts.get("host") or p.host or ""
        base = f"호스트 {host}" if host else ""
        extra = ""
        if rid == "url-http":
            extra = f"스킴 {facts.get('scheme')}"
        elif rid == "url-shortener":
            extra = "단축 도메인"
        elif rid == "url-ip-literal":
            extra = "IP 리터럴 호스트"
        elif rid == "url-userinfo":
            extra = "netloc 에 @ (자격증명)"
        elif rid == "url-punycode":
            extra = f"디코딩 호스트 {facts.get('unicode_host')}"
        elif rid == "url-mixed-script":
            extra = "문자권 " + "+".join(facts.get("scripts") or [])
        elif rid == "url-unicode-host":
            extra = "유니코드 호스트 " + "+".join(facts.get("scripts") or [])
        elif rid == "url-nonstandard-port":
            extra = f"포트 {facts.get('port')}"
        elif rid == "url-long":
            extra = f"길이 {facts.get('url_len')}자"
        elif rid == "url-tracking-params":
            keys = [k for k in facts.get("query_keys", []) if k.startswith("utm_") or k in ("gclid", "fbclid")]
            extra = "키 " + ", ".join(keys[:4])
        elif rid == "malformed-url":
            extra = "스킴 또는 호스트 없음"
        return " · ".join(x for x in (base, extra) if x)
    if rid.startswith("exposure-") and p is not None:
        fields = p.fields
        if rid == "exposure-otp-secret":
            return f"otpauth {fields.get('type')}"
        if rid == "exposure-wifi-password":
            return f"SSID {fields.get('ssid')!r} · 인증 {fields.get('auth')} · 비밀번호 길이 {fields.get('password_length')}자"
        if rid == "exposure-wifi-wep":
            return f"인증 {fields.get('auth')}"
        if rid == "exposure-wifi-open":
            return f"SSID {fields.get('ssid')!r} · 인증 {fields.get('auth')}"
        if rid == "exposure-wifi-enterprise":
            return f"인증 {fields.get('auth')}"
        if rid == "exposure-personal-contact":
            return f"전화 {fields.get('tel')} · 이메일 {fields.get('email')} · 주소 {fields.get('adr')}"
        if rid == "exposure-email-address":
            return f"주소 {fields.get('address', p.raw[:40])}"
        if rid == "exposure-phone-number":
            return f"번호 {fields.get('number', p.raw[:40])}"
        if rid == "exposure-geo-position":
            return f"좌표 {fields.get('coords')}"
    if rid == "no-decoder-reads":
        return "own·opencv·zxing·zbar 모두 실패"
    if rid == "own-decode-failed":
        return f"격자 판독 실패: {d.own_error or '알 수 없음'}"
    if rid == "rs-corrected":
        return f"코드워드 {d.corrected}개 정정 (블록별 {d.block_errors})"
    if rid == "decoders-disagree":
        return "읽은 내용 불일치"
    if rid == "probe-fail-clean" and a.probe:
        return f"축소에서 읽히는 최소 모듈 {a.probe.min_module_px_clean}px"
    if rid.startswith("probe-fail-") and a.probe:
        t = a.probe.trial({"probe-fail-blur": "blur@4px", "probe-fail-jpeg": "jpeg40@4px",
                           "probe-fail-tilt": "tilt12@4px", "probe-fail-washed": "washed@4px"}[rid])
        if t is not None:
            return f"{t.condition} · own {'O' if t.own else '-'} opencv {'O' if t.opencv else '-'} zxing {'O' if t.zxing else '-'}"
    return ""


def evaluate(a: Audit) -> Audit:
    """Apply the rule book to an Audit's measurements (sets findings/score/verdict)."""
    findings: list[Finding] = []
    for r in rules.RULES:
        try:
            hit = bool(r.check(a))
        except Exception:
            hit = False
        if hit:
            findings.append(Finding(r, evidence_for(a, r)))
    score = 100
    for f in findings:
        score -= rules.SCORE_PENALTY[f.severity]
    score = max(0, min(100, score))
    if any(f.severity == rules.BLOCK for f in findings):
        verdict = "hold"
    elif any(f.severity == rules.WARN for f in findings):
        verdict = "warn"
    else:
        verdict = "pass"
    return replace(a, findings=findings, score=score, verdict=verdict)


def audit_image(source: str | Path | Image.Image, *, probe: bool = True, probe_effects: bool = True,
                probe_decoders: bool = True) -> Audit:
    """Measure one QR image and apply every rule."""
    rr = reader.read_image(source, probe_decoders=probe_decoders, decode_payload=True)
    text = next((t for t in (rr.decode.text, rr.decode.opencv_text, rr.decode.zxing_text,
                             rr.decode.zbar_text) if t is not None), None)
    payload = analyze_payload(text) if text is not None else None
    pr = None
    if probe and rr.geometry.found and rr.geometry.module_px and text is not None and rr.image is not None:
        pr = probe_mod.run_probe(rr.image, rr.geometry.module_px, text, include_effects=probe_effects)
    audit = Audit(reader=rr, payload=payload, probe=pr)
    return evaluate(audit)


def audit_text(text: str) -> Audit:
    """Payload-only auditing (no image): URL/exposure rules with a synthetic empty reader."""
    from .reader import ContrastInfo, DecodeInfo, FormatInfo, Geometry, ReaderResult
    rr = ReaderResult(path=None, width=0, height=0, image_mode="", file_bytes=None,
                      geometry=Geometry(found=False), format=None, contrast=None,
                      decode=DecodeInfo(payload=text.encode("utf-8"), text=text, encoding="utf-8",
                                        segments=[], own_ok=True, own_error=None, corrected=0,
                                        block_errors=[], codewords_total=0, codewords_data=0,
                                        used_capacity=0.0))
    a = Audit(reader=rr, payload=analyze_payload(text), probe=None)
    evaluated = evaluate(a)
    # Payload-only: geometry rules were computed against an empty reader; keep only payload/exposure hits.
    keep = [f for f in evaluated.findings if f.group in ("payload", "exposure")]
    score = max(0, min(100, 100 - sum(rules.SCORE_PENALTY[f.severity] for f in keep)))
    verdict = "hold" if any(f.severity == rules.BLOCK for f in keep) else "warn" if keep else "pass"
    return replace(evaluated, findings=keep, score=score, verdict=verdict)
