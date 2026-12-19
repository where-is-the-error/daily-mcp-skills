"""Human-readable reports — every one ends with what the guard does NOT judge."""

from __future__ import annotations

import json
from pathlib import Path

from . import fix as fix_mod
from . import probe as probe_mod
from . import rules as rules_mod
from .audit import Audit

VERDICT_KO = {"pass": "통과", "warn": "주의", "hold": "보류"}
SEVERITY_KO = {"block": "막음", "warn": "주의", "info": "참고"}
SEVERITY_MARK = {"block": "■", "warn": "▲", "info": "·"}
GROUP_KO = {"geometry": "격자·모양", "quiet": "조용한 칸(여백)", "format": "형식·정정",
            "contrast": "명암·색", "print": "크기·인쇄", "payload": "내용·주소",
            "exposure": "노출(민감 정보)", "decode": "판독·손상", "probe": "카메라 시험"}

LIMITS = (
    "한계: 정지된 한 장의 이미지만 봅니다. 카메라 시험은 결정적 열화(축소·흐림·JPEG40·기울기·대비)로 "
    "흉내 낸 것이라 실제 인쇄·조명·카메라·손떨림을 보증하지 않습니다. 인쇄 크기·스캔 거리는 경험칙 "
    "추정값입니다. 로고·스티커로 일부러 가린 코드는 이 도구가 복구하지 않습니다. URL의 실제 목적지 "
    "(리다이렉트·서버 내용)나 도메인 평판, 법적 문제는 판정하지 않습니다. 읽지 못한 것은 통과가 아닙니다."
)


def summary(audit: Audit) -> str:
    c = audit.counts()
    return (f"점수 {audit.score}/100 · 판정 {VERDICT_KO[audit.verdict]} "
            f"(막음 {c['block']} · 주의 {c['warn']} · 참고 {c['info']})")


def header(audit: Audit) -> str:
    r = audit.reader
    g = r.geometry
    name = Path(r.path).name if r.path else "(이미지)"
    parts = [name, f"{r.width}×{r.height}"]
    if r.file_bytes is not None:
        parts.append(f"{r.file_bytes:,}B")
    if g.found and g.version is not None:
        f = r.format
        fmt = f"{f.level}/{f.mask}" if f is not None and f.level else (f"형식 읽힘({f.usage})" if f else "")
        parts.append(f"{g.n_modules}×{g.n_modules} 모듈 (버전 {g.version}) · {fmt}")
        if g.module_px:
            parts.append(f"모듈 {g.module_px:.2f}px")
    else:
        parts.append("격자 판독 실패")
    return " · ".join(parts)


def group_table(audit: Audit) -> str:
    rows = [f"{'영역':<12}{'막음':>4}{'주의':>4}{'참고':>4}"]
    for group in rules_mod.GROUPS:
        fs = audit.by_group(group)
        rows.append(f"{GROUP_KO[group]:<12}"
                    f"{sum(1 for x in fs if x.severity == 'block'):>4}"
                    f"{sum(1 for x in fs if x.severity == 'warn'):>4}"
                    f"{sum(1 for x in fs if x.severity == 'info'):>4}")
    return "\n".join(rows)


def _sorted_findings(audit: Audit, groups: list[str] | None = None,
                     severity: str | None = None) -> list:
    order = {rules_mod.BLOCK: 0, rules_mod.WARN: 1, rules_mod.INFO: 2}
    chosen = [f for f in audit.findings
              if (not groups or f.group in groups) and (not severity or f.severity == severity)]
    return sorted(chosen, key=lambda f: (order[f.severity], f.group, f.id))


def findings(audit: Audit, groups: list[str] | None = None, limit: int = 6,
             severity: str | None = None) -> str:
    chosen = _sorted_findings(audit, groups, severity)
    if not chosen:
        return "걸린 것이 없습니다."
    lines: list[str] = []
    per_group: dict[str, int] = {}
    current = None
    for f in chosen:
        if groups is None and f.group != current:
            current = f.group
            lines.append("")
            lines.append(f"[{GROUP_KO[f.group]}]")
        per_group[f.group] = per_group.get(f.group, 0) + 1
        if per_group[f.group] > limit:
            continue
        mark = SEVERITY_MARK[f.severity]
        lines.append(f"{mark} [{f.id}] {f.rule.title}")
        if f.evidence:
            lines.append(f"    측정 {f.evidence}")
        lines.append(f"    할 일 {f.rule.advice}")
    hidden = sum(max(0, count - limit) for count in per_group.values())
    if hidden:
        lines.append(f"... {hidden}건 더 (limit 을 올리면 보입니다)")
    return "\n".join(lines).strip("\n")


def geometry_text(audit: Audit) -> str:
    g = audit.reader.geometry
    if not g.found:
        return "격자를 찾지 못했습니다 — " + ("; ".join(audit.reader.errors) or "원인 미상")
    q = g.quiet_modules or {}
    m = g.margins_px or {}
    lines = [
        f"격자 {g.n_modules}×{g.n_modules} 모듈 (버전 {g.version}) · 방법 {g.method}",
        f"찾기 패턴 일치 " + " / ".join(f"{s * 100:.1f}%" for s in (g.finder or [])) +
        f" · 타이밍 {(g.timing or 0) * 100:.1f}%" +
        (f" · 정렬 {(g.alignment or 0) * 100:.1f}%" if g.alignment is not None else " · 정렬 패턴 없음(버전 1)"),
        f"모듈 크기 {g.module_px:.3f}px · 기울기 {g.rotated_deg:.2f}° · 모듈 안쪽 번짐 {g.softness:.3f}",
        "조용한 칸(모듈) 좌 {:.2f} · 상 {:.2f} · 우 {:.2f} · 하 {:.2f}".format(
            q.get("left", 0), q.get("top", 0), q.get("right", 0), q.get("bottom", 0)),
        f"여백(px) 좌 {m.get('left', 0)} · 상 {m.get('top', 0)} · 우 {m.get('right', 0)} · 하 {m.get('bottom', 0)}"
        + (f" · 잘림: {', '.join(g.cropped)}" if g.cropped else ""),
        f"데이터 영역 검은 모듈 {((g.data_dark_ratio or 0) * 100):.1f}%",
    ]
    return "\n".join(lines)


def format_text(audit: Audit) -> str:
    f = audit.reader.format
    g = audit.reader.geometry
    if f is None:
        return "형식 정보 없음 (격자를 읽지 못함)"
    d = audit.reader.decode
    lines = [
        f"정정 수준 {f.level or '?'} · 마스크 {f.mask if f.mask is not None else '?'} · 읽는 길 {f.usage}",
        f"형식 복사본1 {f.word1:#06x} (거리 {f.dist1}) · 복사본2 {f.word2:#06x} (거리 {f.dist2})"
        f" · {'일치' if f.copies_agree else '불일치'} · 고정 어두운 모듈 {'O' if f.dark_module else 'X'}"
        + ("" if f.version_info_ok is None else f" · 버전 정보 {'O' if f.version_info_ok else 'X'}"),
        f"코드워드 {d.codewords_data} 데이터 + {d.codewords_total - d.codewords_data} 정정 "
        f"({d.codewords_total}개) · 정원의 {d.used_capacity * 100:.1f}% 사용 · 고친 코드워드 {d.corrected}개",
    ]
    if g.version:
        try:
            from .spec import correctable_codewords, ecc_codewords_per_block, blocks
            if f.level:
                lines.append(
                    f"블록 {sum(n for n, _, _ in blocks(g.version, f.level))}개 · 블록당 정정 "
                    f"{ecc_codewords_per_block(g.version, f.level)}코드워드 중 {correctable_codewords(g.version, f.level)}개 오류까지")
        except Exception:
            pass
    return "\n".join(lines)


def contrast_text(audit: Audit) -> str:
    c = audit.reader.contrast
    if c is None:
        return "색 측정 없음 (격자를 읽지 못함)"
    return "\n".join([
        f"명암비 {c.ratio}:1 · 모듈 RGB{c.dark_rgb} (상대휘도 {c.dark_lum}) · 배경 RGB{c.light_rgb} (상대휘도 {c.light_lum})",
        f"{'반전(밝은 모듈·어두운 배경)' if c.inverted else '정상(어두운 모듈·밝은 배경)'}"
        f" · 모듈 채도 {c.dark_saturation} · 배경 채도 {c.light_saturation}"
        f" · 배경 출처 {c.background_from} · 임계값 {c.threshold}",
        f"알파 채널 {'있음' if c.has_alpha else '없음'}"
        + (" · 배경 투명" if c.transparent_background else ""),
    ])


def payload_text(audit: Audit) -> str:
    p = audit.payload
    if p is None:
        return "읽힌 내용이 없습니다."
    lines = [f"종류 {p.kind} · {p.char_len}자 / {p.byte_len}바이트"]
    if p.kind == "url":
        lines.append(f"주소 {p.raw}")
        if p.host:
            lines.append(f"스킴 {p.scheme} · 호스트 {p.host}" +
                         (f" (디코딩 {p.url_facts.get('unicode_host')})" if p.url_facts.get("unicode_host") else ""))
        if p.url_risks:
            lines.append("주소 위험: " + ", ".join(p.url_risks))
    elif p.kind == "wifi":
        lines.append(f"SSID {p.fields.get('ssid')!r} · 인증 {p.fields.get('auth')}"
                     + (" · 비밀번호 있음(보고서에 싣지 않음)" if p.fields.get("password_present") else " · 비밀번호 없음")
                     + (" · 숨김 SSID" if p.fields.get("hidden") else ""))
    elif p.kind == "vcard":
        lines.append(f"이름 {p.fields.get('fn')!r} · 전화 {p.fields.get('tel')}개 · 이메일 {p.fields.get('email')}개"
                     f" · 주소 {p.fields.get('adr')}개 · 기관 {'있음' if p.fields.get('org') else '없음'}")
    elif p.kind in ("mailto",):
        lines.append(f"이메일 {p.fields.get('address')}")
    elif p.kind in ("tel", "sms"):
        lines.append(f"전화번호 {p.fields.get('number')}")
    elif p.kind == "geo":
        lines.append(f"좌표 {p.fields.get('coords')}")
    elif p.kind == "otpauth":
        lines.append(f"종류 {p.fields.get('type')} — 비밀 값은 보고서에 싣지 않습니다")
    else:
        preview = p.raw if len(p.raw) <= 120 else p.raw[:117] + "..."
        lines.append(f"내용 {preview!r}")
    if p.exposures:
        lines.append("노출: " + ", ".join(p.exposures))
    for note in p.notes:
        lines.append(f"메모 {note}")
    return "\n".join(lines)


def decode_text(audit: Audit) -> str:
    d = audit.reader.decode
    lines = [f"격자 판독 {'O' if d.own_ok else 'X'}" + (f" ({d.own_error})" if d.own_error else "") +
             f" · 정정 {d.corrected}개 · 인코딩 {d.encoding}",
             f"OpenCV {'O' if d.opencv_text is not None else '-'}" +
             ("" if d.opencv_available else " (없음)") +
             f" · zxing {'O' if d.zxing_text is not None else '-'}" +
             (f" (ec {d.zxing_ec})" if d.zxing_ec else "") +
             ("" if d.zxing_available else " (없음)") +
             f" · zbar {'O' if d.zbar_text is not None else '-'}" +
             ("" if d.zbar_available else " (없음)")]
    if d.decoders_agree is not None:
        lines.append("디코더 일치: " + ("O" if d.decoders_agree else "X"))
    texts = [("own", d.text), ("opencv", d.opencv_text), ("zxing", d.zxing_text), ("zbar", d.zbar_text)]
    for name, t in texts:
        if t is not None:
            short = t if len(t) <= 80 else t[:77] + "..."
            lines.append(f"{name:<7} {short!r}")
    return "\n".join(lines)


def probe_text(audit: Audit) -> str:
    if audit.probe is None:
        return "카메라 시험을 하지 않았습니다."
    return probe_mod.summarize(audit.probe)


def print_text(audit: Audit, width_mm: float | None = None) -> str:
    plan = fix_mod.print_plan(audit, width_mm=width_mm)
    if not plan.get("measured"):
        return "인쇄 계획: " + "; ".join(plan.get("notes", []))
    lines = [
        f"모듈 {plan['module_px']}px · 버전 {plan['version']} · 여백 4모듈 포함 한 변 {plan['total_modules_with_quiet']}모듈",
        f"파일을 {plan['dpi']}DPI 그대로 인쇄하면 한 변 {plan['native_side_mm_at_dpi']}mm · 모듈 {plan['native_module_mm_at_dpi']}mm",
        f"최소 인쇄 한 변: 손에 든 폰 {plan['min_side_mm_close']}mm / 벽면 게시 {plan['min_side_mm_poster']}mm",
    ]
    if width_mm is not None and "module_mm" in plan:
        lines.append(f"인쇄 폭 {width_mm:g}mm → 모듈 {plan['module_mm']}mm · 추정 스캔 거리 {plan['scan_distance_cm']}cm"
                     f" · 읽기 가능: {', '.join(plan['readable']) or '어려움'}")
    lines += ["메모 " + n for n in plan["notes"]]
    return "\n".join(lines)


def fix_actions_text(audit: Audit) -> str:
    actions = fix_mod.fix_plan(audit)
    if not actions:
        return "고칠 것이 없습니다."
    lines = []
    for a in actions:
        tag = "사람" if a.manual else "자동"
        lines.append(f"{SEVERITY_MARK[a.severity]} [{a.rule}] ({tag}) {a.action}")
    return "\n".join(lines)


def fix_result_text(r: fix_mod.FixResult) -> str:
    lines = [
        f"새 파일 {r.out_path}",
        f"점수 {r.before_score} → {r.after_score} · 판정 {VERDICT_KO[r.before_verdict]} → {VERDICT_KO[r.after_verdict]}",
        f"정정 {r.ecc_before or '?'} → {r.ecc_after} · 버전 {r.version_before} → {r.version_after} · "
        f"모듈 {None if r.module_px_before is None else round(r.module_px_before, 2)}px → {round(r.module_px_after, 2)}px",
        f"내용 보존: {'O' if r.payload_preserved else 'X'} · 해결 {len(r.resolved)}개 · 남음 {len(r.remaining)}개",
    ]
    if r.resolved:
        lines.append("해결: " + ", ".join(r.resolved))
    if r.remaining:
        lines.append("남음: " + ", ".join(r.remaining))
    lines += ["메모 " + n for n in r.notes]
    return "\n".join(lines)


def compare_text(diff: dict) -> str:
    b, a = diff["before"], diff["after"]
    lines = [f"점수 {b['score']} → {a['score']} · 판정 {VERDICT_KO[b['verdict']]} → {VERDICT_KO[a['verdict']]}",
             f"모듈 {b['modules']} → {a['modules']} · 버전 {b['version']} → {a['version']} · "
             f"모듈px {b['module_px']} → {a['module_px']} · 명암비 {b['contrast']} → {a['contrast']} · "
             f"정정 {b['ecc']} → {a['ecc']}",
             f"해결 {len(diff['resolved'])}개: {', '.join(diff['resolved']) or '없음'}",
             f"새로 생김: {', '.join(diff['new']) or '없음'} · 내용 같음: {'O' if diff['same_payload'] else 'X'}"]
    return "\n".join(lines)


def to_dict(audit: Audit) -> dict:
    r = audit.reader
    g = r.geometry
    f = r.format
    c = r.contrast
    d = r.decode
    p = audit.payload
    out = {
        "file": r.path, "width": r.width, "height": r.height, "file_bytes": r.file_bytes,
        "score": audit.score, "verdict": audit.verdict, "counts": audit.counts(),
        "geometry": {
            "found": g.found, "method": g.method, "n_modules": g.n_modules, "version": g.version,
            "module_px": g.module_px, "finder": g.finder, "timing": g.timing,
            "alignment": g.alignment, "quiet_modules": g.quiet_modules, "cropped": g.cropped,
            "softness": g.softness, "data_dark_ratio": g.data_dark_ratio, "rotated_deg": g.rotated_deg,
        },
        "format": None if f is None else {
            "level": f.level, "mask": f.mask, "word1": f.word1, "word2": f.word2,
            "dist1": f.dist1, "dist2": f.dist2, "copies_agree": f.copies_agree,
            "dark_module": f.dark_module, "version_info_ok": f.version_info_ok, "usage": f.usage,
        },
        "contrast": None if c is None else {
            "ratio": c.ratio, "dark_rgb": c.dark_rgb, "light_rgb": c.light_rgb,
            "inverted": c.inverted, "dark_saturation": c.dark_saturation,
            "light_saturation": c.light_saturation, "background_from": c.background_from,
            "transparent_background": c.transparent_background,
        },
        "decode": {
            "own_ok": d.own_ok, "own_error": d.own_error, "text": d.text, "encoding": d.encoding,
            "corrected": d.corrected, "block_errors": d.block_errors,
            "used_capacity": d.used_capacity, "opencv_text": d.opencv_text,
            "zxing_text": d.zxing_text, "zbar_text": d.zbar_text,
            "decoders_agree": d.decoders_agree, "segments": d.segments,
        },
        "payload": None if p is None else {
            "kind": p.kind, "byte_len": p.byte_len, "fields": p.fields, "url_risks": p.url_risks,
            "url_facts": p.url_facts, "exposures": p.exposures, "notes": p.notes,
        },
        "findings": [x.as_dict() for x in _sorted_findings(audit)],
        "probe": None if audit.probe is None else {
            "tested": audit.probe.tested, "min_module_px_clean": audit.probe.min_module_px_clean,
            "trials": [t.as_dict() for t in audit.probe.trials],
        },
    }
    return out


def to_json(audit: Audit) -> str:
    return json.dumps(to_dict(audit), ensure_ascii=False, indent=2)
