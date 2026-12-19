"""내용 만들기·읽기 — 구조화 빌더, URL 위험, 노출(민감 정보)."""

from __future__ import annotations

import pytest

from qr_guard.payload import analyze_payload, build_payload


def test_build_url_adds_https():
    assert build_payload("url", {"url": "example.com"}) == "https://example.com"
    assert build_payload("url", {"url": "http://example.com"}) == "http://example.com"
    assert build_payload("url", {"url": "https://example.com/a?b=1"}) == "https://example.com/a?b=1"


def test_build_url_requires_url():
    with pytest.raises(ValueError):
        build_payload("url", {})


def test_build_text():
    assert build_payload("text", {"text": "안녕하세요"}) == "안녕하세요"
    with pytest.raises(ValueError):
        build_payload("text", {"text": ""})


def test_build_wifi_escape_roundtrip():
    payload = build_payload("wifi", {"ssid": "my;net:work", "password": 'p@ss;"word\\', "auth": "WPA"})
    assert payload.startswith("WIFI:T:WPA;S:my\\;net\\:work;P:")
    assert payload.endswith(";;")
    info = analyze_payload(payload)
    assert info.kind == "wifi"
    assert info.fields["ssid"] == "my;net:work"
    assert info.fields["password_present"] is True
    assert info.fields["password_length"] == len('p@ss;"word\\')
    assert "password" not in info.fields
    assert "wifi-password" in info.exposures


def test_wifi_secret_not_in_report_text():
    from qr_guard import audit, report
    payload = build_payload("wifi", {"ssid": "pierrot", "password": "supersecret"})
    a = audit.audit_text(payload)
    text = report.payload_text(a)
    assert "supersecret" not in text
    assert "pierrot" in text


def test_build_wifi_open():
    payload = build_payload("wifi", {"ssid": "guest"})
    assert payload == "WIFI:T:nopass;S:guest;;"
    assert "wifi-open" in analyze_payload(payload).exposures


def test_build_wifi_hidden_and_wep():
    p = build_payload("wifi", {"ssid": "x", "password": "abc", "auth": "WEP", "hidden": True})
    info = analyze_payload(p)
    assert info.fields["hidden"] is True
    assert "wifi-wep" in info.exposures and "wifi-password" in info.exposures


def test_build_wifi_bad_auth():
    with pytest.raises(ValueError):
        build_payload("wifi", {"ssid": "x", "auth": "WPA9"})


def test_build_vcard_crlf_and_parse():
    payload = build_payload("vcard", {"fn": "김삐에로", "org": "병권이네", "tel": "010-3156-8044",
                                      "email": "a@b.co", "n": "김;삐에로"})
    assert "\r\n" in payload and payload.startswith("BEGIN:VCARD\r\nVERSION:3.0\r\n")
    assert payload.endswith("END:VCARD")
    info = analyze_payload(payload)
    assert info.kind == "vcard"
    assert info.fields["fn"] == "김삐에로"
    assert info.fields["tel"] == 1 and info.fields["email"] == 1
    assert "personal-contact" in info.exposures


def test_build_vcard_missing_name():
    with pytest.raises(ValueError):
        build_payload("vcard", {"tel": "010-0000-0000"})


def test_build_email_encodes_subject():
    payload = build_payload("email", {"to": "a@b.co", "subject": "안녕 하세요", "body": "x=1&y=2"})
    assert payload.startswith("mailto:a@b.co?subject=")
    assert "x%3D1%26y%3D2" in payload
    info = analyze_payload(payload)
    assert info.kind == "mailto" and info.exposures == ["email-address"]


def test_build_tel_and_validation():
    assert build_payload("tel", {"number": "+82 10-3156-8044"}) == "tel:+82 10-3156-8044"
    assert analyze_payload("tel:010-1234-5678").kind == "tel"
    assert "phone-number" in analyze_payload("tel:010-1234-5678").exposures
    with pytest.raises(ValueError):
        build_payload("tel", {"number": "abc"})


def test_build_sms():
    payload = build_payload("sms", {"number": "010-1234-5678", "body": "예약"})
    assert payload == "SMSTO:010-1234-5678:예약"
    info = analyze_payload(payload)
    assert info.kind == "sms" and info.fields["number"] == "010-1234-5678"


def test_build_geo():
    payload = build_payload("geo", {"lat": 37.3438, "lon": 126.7998})
    assert payload == "geo:37.343800,126.799800"
    assert "geo-position" in analyze_payload(payload).exposures
    with pytest.raises(ValueError):
        build_payload("geo", {"lat": 200, "lon": 0})


def test_build_unknown_kind():
    with pytest.raises(ValueError):
        build_payload("nope", {})


def test_analyze_url_clean():
    info = analyze_payload("https://example.com/show?id=1")
    assert info.kind == "url"
    assert info.host == "example.com" and info.scheme == "https"
    assert info.url_risks == []
    assert info.exposures == []


def test_analyze_url_http_and_shortener_and_tracking():
    info = analyze_payload("http://bit.ly/3xAbCd?utm_source=qr&utm_campaign=poster&x=1")
    assert set(info.url_risks) >= {"http", "shortener", "tracking-params"}
    assert info.url_facts["query_keys"] == ["utm_source", "utm_campaign", "x"]


def test_analyze_url_ip_literal():
    info = analyze_payload("http://192.168.0.10:8080/admin")
    assert "ip-literal" in info.url_risks and "nonstandard-port" in info.url_risks
    info6 = analyze_payload("https://[::1]/x")
    assert "ip-literal" in info6.url_risks


def test_analyze_url_userinfo():
    info = analyze_payload("https://admin:secret@example.com/")
    assert "userinfo" in info.url_risks
    assert "url-credentials" in info.exposures


def test_analyze_url_punycode_and_mixed_script():
    mixed = "https://\u0430pple.com"  # Cyrillic а + Latin pple
    info = analyze_payload(mixed)
    assert "mixed-script" in info.url_risks
    assert "LATIN" in info.url_facts["scripts"] and "CYRILLIC" in info.url_facts["scripts"]
    puny = analyze_payload("https://xn--pple-43d.com/")
    assert "punycode" in puny.url_risks
    assert puny.url_facts["unicode_host"].startswith("\u0430pple")


def test_analyze_url_unicode_single_script_host():
    info = analyze_payload("https://한글도메인.kr/x")
    assert "unicode-host" in info.url_risks
    assert "mixed-script" not in info.url_risks


def test_analyze_url_localhost_and_malformed():
    assert "local-host" in analyze_payload("http://localhost:3000/").url_risks
    assert "local-host" in analyze_payload("http://printer.local/x").url_risks
    bad = analyze_payload("https:///path-only")
    assert "malformed-url" in bad.url_risks


def test_analyze_url_long_and_contact():
    url = "https://example.com/" + "a" * 300
    assert "long-url" in analyze_payload(url).url_risks
    contact = analyze_payload("https://example.com/u?email=a@b.co")
    assert "contact-in-url" in contact.exposures
    phone = analyze_payload("https://example.com/u?tel=010-3156-8044")
    assert "contact-in-url" in phone.exposures


def test_analyze_otpauth():
    info = analyze_payload("otpauth://totp/Example:alice?secret=JBSWY3DPEHPK3PXP&issuer=Example")
    assert info.kind == "otpauth"
    assert "otp-secret" in info.exposures
    assert "secret" not in str(info.fields)


def test_analyze_plain_text_with_contacts():
    info = analyze_payload("문의 010-3156-8044 또는 a@b.co")
    assert info.kind == "text"
    assert "phone-number" in info.exposures and "email-address" in info.exposures


def test_analyze_control_chars():
    info = analyze_payload("hello\x00world")
    assert info.control_chars is True
    assert analyze_payload("line1\r\nline2\tend").control_chars is False


def test_analyze_wifi_enterprise():
    info = analyze_payload("WIFI:T:WPA2-EAP;S:CORP;I:user;;")
    assert "wifi-enterprise" in info.exposures


def test_analyze_wifi_unescape_ssid():
    info = analyze_payload("WIFI:T:WPA;S:a\\;b;P:12345678;;")
    assert info.fields["ssid"] == "a;b"
    assert info.fields["password_length"] == 8
