"""예제 before → after — 0점 보류에서 100점 통과로."""

from __future__ import annotations

from pathlib import Path

from nginx_guard.audit import audit, compare
from nginx_guard.model import load_model

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"


def before():
    return audit(load_model(EXAMPLES / "before" / "nginx.conf"))


def after():
    return audit(load_model(EXAMPLES / "after" / "nginx.conf"))


def test_before_is_zero_and_hold():
    result = before()
    assert result.score == 0
    assert result.verdict == "보류"
    assert result.exit_code == 2
    assert result.counts["block"] >= 5


def test_before_has_known_traps():
    rules = {finding.rule for finding in before().findings}
    for rule in ("include-missing", "alias-traversal", "proxy-pass-uri-regex",
                 "try-files-named-missing", "rewrite-identity-loop",
                 "proxy-pass-variable-no-resolver", "add-header-inheritance",
                 "hsts-missing", "tls-old-protocol"):
        assert rule in rules, rule


def test_before_has_no_syntax_errors():
    rules = {finding.rule for finding in before().findings}
    assert "syntax-error" not in rules


def test_after_is_perfect():
    result = after()
    assert result.score == 100
    assert result.verdict == "통과"
    assert result.findings == [], [f"{f.rule} {f.where}" for f in result.findings]


def test_after_structure():
    model = load_model(EXAMPLES / "after" / "nginx.conf")
    summary = model.summary()
    assert summary["servers"] == 2
    assert summary["locations"] == 11
    assert summary["files"] == 13
    assert summary["errors"] == 0
    assert all(not include.missing for include in model.loaded.includes)


def test_before_structure():
    model = load_model(EXAMPLES / "before" / "nginx.conf")
    assert model.summary()["servers"] == 3
    assert model.summary()["locations"] == 14
    assert any(include.missing for include in model.loaded.includes)


def test_compare_fixes_many_rules():
    diff = compare(before(), after())
    assert diff.score_delta == 100
    assert diff.verdict_changed
    assert len(diff.fixed) >= 25
    assert diff.added == []


def test_after_has_hsts_and_redirect():
    model = load_model(EXAMPLES / "after" / "nginx.conf")
    ssl_server = next(server for server in model.servers if server.ssl)
    names = {d.args[0].lower() for d in ssl_server.effective("add_header")}
    assert "strict-transport-security" in names
    plain = next(server for server in model.servers if 80 in server.ports)
    assert any("https://" in " ".join(d.args) for d in plain.own("return"))
