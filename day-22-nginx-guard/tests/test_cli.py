"""CLI — 종료 코드와 출력."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from nginx_guard.cli import main

ROOT = Path(__file__).resolve().parent.parent
BEFORE = str(ROOT / "examples" / "before")
AFTER = str(ROOT / "examples" / "after")


def test_check_before_hold(capsys):
    assert main(["check", BEFORE]) == 2
    out = capsys.readouterr().out
    assert "점수 0/100" in out and "판정 보류" in out


def test_check_after_pass(capsys):
    assert main(["check", AFTER]) == 0
    out = capsys.readouterr().out
    assert "점수 100/100" in out and "판정 통과" in out


def test_check_json(capsys):
    assert main(["check", BEFORE, "--json"]) == 2
    data = json.loads(capsys.readouterr().out)
    assert data["score"] == 0 and data["verdict"] == "보류"
    assert data["summary"]["servers"] == 3
    assert any(f["rule"] == "alias-traversal" for f in data["findings"])


def test_check_limit_zero_no_ellipsis(capsys):
    main(["check", BEFORE, "--limit", "0"])
    out = capsys.readouterr().out
    assert "외 " not in out


def test_check_missing_file(capsys):
    assert main(["check", "/no/such/nginx.conf"]) == 4
    assert "오류" in capsys.readouterr().err


def test_check_directory_path(capsys):
    assert main(["check", str(ROOT / "examples" / "after")]) == 0
    assert "nginx.conf" in capsys.readouterr().out


def test_resolve_plain(capsys):
    code = main(["resolve", BEFORE, "--host", "shop.example.com", "--uri", "/api/v1/orders"])
    out = capsys.readouterr().out
    assert code == 3  # 정규식 proxy_pass URI — 설정 오류
    assert "~^/api/v[0-9]+/" in out


def test_resolve_json(capsys):
    code = main(["resolve", AFTER, "--host", "shop.example.com", "--uri", "/api/users",
                 "--port", "443", "--scheme", "https", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert code == 0
    assert data["handler"] == "proxy"
    assert data["uri"] == "/api/users"


def test_resolve_no_locations(capsys):
    code = main(["resolve", BEFORE, "--host", "shop.example.com", "--uri", "/files/x"])
    assert code == 0
    out = capsys.readouterr().out
    assert "static" in out and "/srv/www/files/" in out


def test_servers(capsys):
    assert main(["servers", BEFORE]) == 0
    out = capsys.readouterr().out
    assert "shop.example.com" in out and "default_server" in out


def test_locations(capsys):
    assert main(["locations", BEFORE, "--server", "2"]) == 0
    out = capsys.readouterr().out
    assert "443" in out or "/" in out


def test_locations_bad_server(capsys):
    assert main(["locations", BEFORE, "--server", "9"]) == 4
    assert "오류" in capsys.readouterr().err


def test_headers(capsys):
    assert main(["headers", BEFORE, "--host", "shop.example.com", "--uri", "/api/x"]) == 0
    out = capsys.readouterr().out
    assert "Access-Control-Allow-Origin" in out


def test_upstreams(capsys):
    assert main(["upstreams", BEFORE]) == 0
    out = capsys.readouterr().out
    assert "app_backend" in out and "stale_backend" in out


def test_tls(capsys):
    assert main(["tls", BEFORE]) == 0
    out = capsys.readouterr().out
    assert "TLS" in out and "ssl_protocols" in out


def test_compare(capsys):
    assert main(["compare", BEFORE, AFTER]) == 0
    out = capsys.readouterr().out
    assert "0 → 100" in out and "해결된 규칙" in out


def test_rules(capsys):
    assert main(["rules"]) == 0
    assert "proxy-pass-uri-regex" in capsys.readouterr().out


def test_rules_area(capsys):
    assert main(["rules", "--area", "TLS"]) == 0
    out = capsys.readouterr().out
    assert "tls-old-protocol" in out and "alias-traversal" not in out


def test_explain(capsys):
    assert main(["explain", "alias-traversal"]) == 0
    assert "왜:" in capsys.readouterr().out


def test_explain_unknown(capsys):
    assert main(["explain", "no-such"]) == 1


def test_overview(capsys):
    assert main(["overview", BEFORE]) == 0
    assert "영역별" in capsys.readouterr().out


def test_area_filter(capsys):
    main(["check", BEFORE, "--area", "TLS"])
    out = capsys.readouterr().out
    assert "tls-old-protocol" in out


def test_version():
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0


def test_requires_command():
    with pytest.raises(SystemExit) as exc:
        main([])
    assert exc.value.code == 2
