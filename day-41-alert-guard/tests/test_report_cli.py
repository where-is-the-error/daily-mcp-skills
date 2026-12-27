"""보고서와 CLI."""

from __future__ import annotations

import io
import json
from contextlib import redirect_stdout
from pathlib import Path

import pytest

import testkit as T
from alert_guard import cli as C
from alert_guard import model as M
from alert_guard import report as R
from alert_guard import rule_defs as RD

BEFORE = str(T.EXAMPLES / "before")
AFTER = str(T.EXAMPLES / "after")


def _run(argv, capsys):
    code = C.main(argv)
    captured = capsys.readouterr()
    return code, captured.out + captured.err


def test_check_before_exit_code_and_summary(capsys):
    code, out = _run(["check", BEFORE, "--grouped", "--limit", "5"], capsys)
    assert code == 2
    assert "0/100" in out and "판정 보류" in out and "── 막음" in out


def test_check_after_exit_code_zero(capsys):
    code, out = _run(["check", AFTER], capsys)
    assert code == 0 and "100/100" in out and "판정 통과" in out


def test_check_json_payload(capsys):
    code, out = _run(["check", BEFORE, "--json"], capsys)
    data = json.loads(out)
    assert code == 2 and data["score"] == 0 and data["verdict"] == "hold"
    assert data["counts"]["block"] == 61 and len(data["findings"]) > 100
    assert "summary" in data and data["policy"]["scrape_interval"] == "15s"


def test_check_sections_rules_routes_simulate(capsys):
    code, out = _run(["check", AFTER, "--rules", "--routes", "--simulate"], capsys)
    assert "규칙 파일 rules.yml" in out and "api-recording" in out
    assert "Alertmanager 설정 alertmanager.yml" in out and "[api-team]" in out
    assert "HighLatency [firing] → api-team" in out and "억제 ← #0" in out


def test_check_plan_and_verification(capsys):
    code, out = _run(["check", BEFORE, "--plan", "--verification"], capsys)
    assert "자동 수정 가능" in out and "검증 계획" in out and "promtool check rules" in out


def test_check_expr_flag(capsys):
    code, out = _run(["check", AFTER, "--expr", "sum by (job) (rate(http_requests_total[5m])) > 0.05"], capsys)
    assert "파싱 성공" in out and "http_requests_total" in out and "rate 300s" in out


def test_check_policy_overrides(capsys):
    code, out = _run(["check", AFTER, "--scrape", "1m", "--eval", "2m", "--now", "2026-12-26T01:00:00Z"], capsys)
    assert "판정" in out


def test_expr_subcommand(capsys):
    code, out = _run(["expr", "histogram_quantile(0.95, sum by (le, job) (rate(x_bucket[5m])))", "--scrape", "15s"], capsys)
    assert code == 0 and "파싱 성공" in out and "histogram_quantile" in out and "20.0배" in out


def test_expr_subcommand_error_and_json(capsys):
    code, out = _run(["expr", "sum(rate(x_total[5m])", "--json"], capsys)
    data = json.loads(out)
    assert data["ok"] is False and data["error_kind"] == "unclosed_paren"


def test_route_subcommand(capsys):
    code, out = _run(["route", AFTER + "/alertmanager.yml", "--label", "alertname=HighLatency",
                      "--label", "severity=critical", "--label", "team=api", "--label", "job=api"], capsys)
    assert code == 0 and "api-team" in out and "묶음 라벨" in out


def test_route_subcommand_requires_labels(capsys):
    with pytest.raises(SystemExit):
        C.main(["route", AFTER + "/alertmanager.yml"])


def test_fix_subcommand_and_overwrite(tmp_path, capsys):
    out_path = tmp_path / "rules-fixed.yml"
    code, out = _run(["fix", BEFORE + "/rules.yml", "--out", str(out_path)], capsys)
    assert code == 2 and "새 파일" in out and "자동 수정 4개" in out
    assert "전: 0/100" in out and "후:" in out
    assert out_path.exists()
    code2, out2 = _run(["fix", BEFORE + "/rules.yml", "--out", str(out_path)], capsys)
    assert code2 == 1 and "오류" in out2


def test_fix_subcommand_alertmanager(tmp_path, capsys):
    out_path = tmp_path / "am-fixed.yml"
    code, out = _run(["fix", BEFORE + "/alertmanager.yml", "--out", str(out_path)], capsys)
    assert "자동 수정 2개" in out and "match/match_re" in out
    assert out_path.exists()


def test_catalog_and_explain(capsys):
    code, out = _run(["catalog", "--area", "expr"], capsys)
    assert "expr-" in out and "규칙 207종" in out
    code2, out2 = _run(["catalog", "--json"], capsys)
    items = json.loads(out2)
    assert len(items) == len(RD.RULES) == 207
    code3, out3 = _run(["explain", "expr-empty-selector"], capsys)
    assert "막음" in out3 and "할 일" in out3


def test_catalog_rejects_unknown_area(capsys):
    with pytest.raises(SystemExit):
        C.main(["catalog", "--area", "nope"])


def test_overview(capsys):
    code, out = _run(["overview"], capsys)
    assert "하지 않는 것" in out and "규칙 207종" in out and "툴 24개" in out


def test_check_missing_path(capsys):
    with pytest.raises(SystemExit):
        C.main(["check", "/definitely/not/here"])


def test_check_single_alertmanager_file(capsys):
    code, out = _run(["check", AFTER + "/alertmanager.yml", "--json"], capsys)
    data = json.loads(out)
    assert code == 0 and data["verdict"] == "pass"
    assert data["counts"]["block"] == 0 and data["counts"]["warn"] == 0
    assert data["area_counts"]["am_route"] == 1   # continue 참고만


def test_check_single_alerts_file(capsys):
    code, out = _run(["check", AFTER + "/alerts.yaml", "--rules"], capsys)
    assert code == 2   # 알림만 있으면 읽을 규칙·설정이 없다 → bundle-no-input


def test_report_helpers_do_not_crash():
    bundle, res = T.load_example("before")
    assert "규칙 파일" in R.header(bundle)
    assert R.finding_line(res.findings[0]).startswith("  [")
    assert R.catalog_text("bundle").startswith("규칙 207종")
    assert "라우트 9" in R.alertmanager_report_text(bundle.alertmanager)
    assert "침묵" in R.silence_text(bundle)
    assert "억제 규칙" in R.inhibit_text(bundle)
    after_bundle, _ = T.load_example("after")
    assert "route `default`" in R.route_simulate_text(after_bundle, {"alertname": "X", "severity": "debug", "team": "api"})
    assert R.expr_summary("up == 0")["ok"] is True


def test_fix_does_not_touch_other_files(tmp_path):
    before_files = sorted(p.name for p in (T.EXAMPLES / "before").iterdir())
    C.main(["fix", BEFORE + "/rules.yml", "--out", str(tmp_path / "out.yml")])
    assert sorted(p.name for p in (T.EXAMPLES / "before").iterdir()) == before_files
