"""보고서 — CLI 와 MCP 가 같이 쓰는 렌더러."""

from __future__ import annotations

from nginx_guard import report
from nginx_guard.audit import audit, compare
from nginx_guard.resolver import Request, resolve

from conftest import build_model, clean_config


def test_render_summary_contains_score():
    model = build_model("listen 80;")
    text = report.render_summary(audit(model))
    assert "점수" in text and "판정" in text and "nginx-guard" in text


def test_render_summary_limit_zero():
    model = build_model("listen 80; ssl_protocols TLSv1;")
    text = report.render_summary(audit(model), limit=0)
    assert "외 " not in text


def test_render_summary_clean():
    model = build_model(clean_config())
    text = report.render_summary(audit(model))
    assert "막는 것도" in text


def test_render_servers_lists_locations():
    model = build_model("location /a/ { return 200 a; } location = /b { return 200 b; }")
    text = report.render_servers(model)
    assert "/a/" in text and "= /b" in text
    assert "prefix" in text and "정확" in text


def test_render_servers_empty():
    model = build_model("http { server_tokens off; }")
    assert "server 블록이 없습니다" in report.render_servers(model)


def test_render_resolution_shows_handler():
    model = build_model("location / { proxy_pass http://127.0.0.1:8080/v1/; }")
    text = report.render_resolution(resolve(model, Request(uri="/x", host="t.test")))
    assert "proxy" in text and "/v1/x" in text


def test_render_resolution_error():
    model = build_model("location ~ ^/a/ { proxy_pass http://127.0.0.1:1/v1/; }")
    text = report.render_resolution(resolve(model, Request(uri="/a/x", host="t.test")))
    assert "설정 오류" in text


def test_render_headers_warns_inheritance():
    model = build_model("""
    add_header X-Parent 1 always;
    location / { add_header X-Child 2 always; return 200 ok; }
    """)
    text = report.render_headers(model, Request(uri="/", host="t.test"))
    assert "상속되지 않습니다" in text
    assert "X-Child" in text and "X-Parent" not in text.split("실제로 나가는")[1]


def test_render_upstreams():
    model = build_model("upstream app { server 1.1.1.1:80 weight=2; keepalive 16; } server { listen 80; }")
    text = report.render_upstreams(model)
    assert "app" in text and "weight=2" in text and "keepalive" in text


def test_render_upstreams_empty():
    model = build_model("server { listen 80; }")
    assert "upstream 블록이 없습니다" in report.render_upstreams(model)


def test_render_tls():
    model = build_model("""
    ssl_protocols TLSv1.2 TLSv1.3;
    server { listen 443 ssl; server_name a.test; ssl_certificate /a; ssl_certificate_key /b;
              add_header Strict-Transport-Security "max-age=31536000" always; }
    """)
    text = report.render_tls(model)
    assert "TLSv1.2" in text and "/a" in text and "31536000" in text


def test_render_rules():
    text = report.render_rules()
    assert "proxy-pass-uri-regex" in text
    assert "합계" in text


def test_render_rules_filter_area():
    text = report.render_rules("TLS")
    assert "tls-old-protocol" in text and "alias-traversal" not in text


def test_render_explain():
    text = report.render_explain("alias-traversal")
    assert "왜:" in text and "고치기:" in text


def test_render_explain_unknown():
    assert "규칙이 없습니다" in report.render_explain("no-such-rule")


def test_render_compare():
    before = audit(build_model("ssl_protocols TLSv1;"))
    after = audit(build_model("ssl_protocols TLSv1.2; server_tokens off;"))
    text = report.render_compare(compare(before, after))
    assert "해결된 규칙" in text and "tls-old-protocol" in text


def test_render_overview():
    model = build_model("listen 80; ssl_protocols TLSv1;")
    text = report.render_overview(model, audit(model))
    assert "영역별" in text and "많이 걸린 규칙" in text


def test_finding_line():
    result = audit(build_model("listen 80;"))
    assert "[info]" in report.finding_line(result.findings[0])


def test_server_by_ref_index_and_name():
    model = build_model("server { listen 80; server_name a.test; } server { listen 81; server_name b.test; }")
    assert report._server_by_ref(model, "1").names == ["b.test"]
    assert report._server_by_ref(model, "a.test").names == ["a.test"]


def test_server_by_ref_out_of_range():
    model = build_model("server { listen 80; }")
    try:
        report._server_by_ref(model, "9")
    except ValueError as exc:
        assert "9" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("ValueError 가 필요합니다")
