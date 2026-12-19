"""보고서 — 사람이 읽는 글과 JSON 이 같은 사실을 말하는가."""

from __future__ import annotations

import json

from qr_guard import audit as audit_mod
from qr_guard import fix as fix_mod
from qr_guard import report


def _good(make_image):
    return audit_mod.audit_image(make_image("https://ex.kr", ecc="Q"), probe=False)


def _bad(make_image):
    return audit_mod.audit_image(
        make_image("https://ex.kr/show", ecc="L", scale=2, border=0,
                   dark=(255, 140, 0), light=(18, 24, 48)))


def test_summary_and_header(make_image, tmp_path):
    a = _good(make_image)
    s = report.summary(a)
    assert "100/100" in s and "통과" in s and "막음 0" in s
    h = report.header(a)
    assert "25×25 모듈" in h and "버전 2" in h and "Q/" in h and "8.00px" in h
    assert ".png" in h and "B" in h


def test_header_not_found(tmp_path):
    from PIL import Image
    path = tmp_path / "blank.png"
    Image.new("RGB", (60, 60), "white").save(path)
    a = audit_mod.audit_image(path, probe=False)
    assert "격자 판독 실패" in report.header(a)


def test_group_table_has_all_groups(make_image):
    table = report.group_table(_bad(make_image))
    for ko in ("격자·모양", "조용한 칸", "형식·정정", "명암·색", "내용·주소", "노출"):
        assert ko in table
    assert len(table.splitlines()) == 1 + 9


def test_findings_empty_and_limited(make_image):
    good = _good(make_image)
    assert report.findings(good) == "걸린 것이 없습니다."
    bad = _bad(make_image)
    text = report.findings(bad, limit=1)
    assert "건 더" in text
    full = report.findings(bad, limit=50)
    assert "할 일" in full and "측정" in full
    only_block = report.findings(bad, severity="block", limit=50)
    assert "■" in only_block and "▲" not in only_block


def test_findings_group_filter(make_image):
    bad = _bad(make_image)
    text = report.findings(bad, groups=["quiet"], limit=10)
    assert "quiet-zone" in text and "ecc-l" not in text


def test_geometry_and_format_and_contrast_text(make_image):
    a = _good(make_image)
    g = report.geometry_text(a)
    assert "격자 25×25" in g and "찾기 패턴" in g and "조용한 칸" in g
    f = report.format_text(a)
    assert "정정 수준 Q" in f and "마스크" in f and "코드워드" in f
    c = report.contrast_text(a)
    assert "21.0:1" in c and "정상" in c

    blank = audit_mod.audit_text("https://ex.kr")
    assert "찾지 못했습니다" in report.geometry_text(blank)
    assert report.format_text(blank).startswith("형식 정보 없음")
    assert report.contrast_text(blank).startswith("색 측정 없음")


def test_payload_text_kinds(make_image):
    url = audit_mod.audit_text("https://ex.kr/a?utm_source=x")
    t = report.payload_text(url)
    assert "종류 url" in t and "ex.kr" in t and "tracking-params" in t

    wifi = audit_mod.audit_text("WIFI:T:WPA;S:pierrot;P:secret1234;;")
    tw = report.payload_text(wifi)
    assert "secret1234" not in tw and "pierrot" in tw and "비밀번호 있음" in tw

    vcard = audit_mod.audit_text("BEGIN:VCARD\r\nFN:홍길동\r\nTEL:010-1234-5678\r\nEND:VCARD")
    tv = report.payload_text(vcard)
    assert "홍길동" in tv and "전화 1개" in tv

    geo = audit_mod.audit_text("geo:37.3438,126.7998")
    assert "좌표" in report.payload_text(geo)
    otp = audit_mod.audit_text("otpauth://totp/x?secret=ABC")
    assert "비밀 값은 보고서에 싣지 않습니다" in report.payload_text(otp)
    assert report.payload_text(audit_mod.audit_text("mailto:a@b.co")).count("a@b.co") == 1


def test_payload_text_none(make_image):
    a = audit_mod.audit_image(make_image(), probe=False)
    assert "없습니다" not in report.payload_text(a)  # payload exists on a real image
    from PIL import Image
    blank = audit_mod.audit_image(Image.new("RGB", (80, 80), "white"), probe=False)
    assert report.payload_text(blank) == "읽힌 내용이 없습니다."


def test_decode_text(make_image):
    a = _good(make_image)
    t = report.decode_text(a)
    assert "격자 판독 O" in t and "OpenCV" in t and "zxing" in t
    assert "디코더 일치: O" in t


def test_probe_text(make_image):
    a = _bad(make_image)
    assert "카메라 시험" in report.probe_text(a)
    assert report.probe_text(audit_mod.audit_text("x")) == "카메라 시험을 하지 않았습니다."


def test_print_text(make_image):
    a = _good(make_image)
    t = report.print_text(a, width_mm=60)
    assert "300DPI" in t and "60mm" in t and "스캔 거리" in t
    assert "인쇄 계획:" in report.print_text(audit_mod.audit_text("x"))


def test_fix_actions_and_result_text(make_image, tmp_path):
    bad = _bad(make_image)
    actions = report.fix_actions_text(bad)
    assert "(자동)" in actions and "[quiet-zone-missing]" in actions or "quiet-zone-missing" in actions
    assert report.fix_actions_text(_good(make_image)) == "고칠 것이 없습니다."
    result = fix_mod.write_fixed_image(bad, tmp_path / "fixed.png")
    text = report.fix_result_text(result)
    assert "점수 0 → 100" in text and "내용 보존: O" in text and "해결" in text


def test_compare_text(make_image, tmp_path):
    bad = _bad(make_image)
    good = audit_mod.audit_image(make_image("https://ex.kr/show", ecc="Q"), probe=False)
    text = report.compare_text(fix_mod.compare_audits(bad, good))
    assert "해결" in text and "내용 같음: O" in text


def test_to_dict_and_json(make_image):
    a = _bad(make_image)
    d = report.to_dict(a)
    assert d["verdict"] == "hold" and d["score"] == 0
    assert d["geometry"]["found"] is True
    assert d["format"]["level"] == "L"
    assert d["contrast"]["inverted"] is True
    assert d["decode"]["text"] == "https://ex.kr/show"
    assert d["payload"]["kind"] == "url"
    assert any(f["id"] == "ecc-l" for f in d["findings"])
    assert d["probe"]["trials"]
    parsed = json.loads(report.to_json(a))
    assert parsed["score"] == a.score and parsed["verdict"] == a.verdict


def test_limits_text():
    assert report.LIMITS.startswith("한계:") and "카메라" in report.LIMITS and "통과가 아닙니다" in report.LIMITS
