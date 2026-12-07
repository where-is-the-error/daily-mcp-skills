"""보고서 — 값이 새지 않는지, 표가 맞는지."""

from __future__ import annotations

import json

from conftest import assert_no_secret_text, findings, run
from env_guard import report
from env_guard.audit import audit
from env_guard.project import load_project

SECRET = "sk_live_51H8xQ2abcdef"


def test_render_header_and_verdict(example_before):
    text = report.render(example_before)
    assert text.startswith("env-guard —")
    assert "판정 보류" in text
    assert "규칙 53종" in text


def test_render_lists_rule_ids(example_before):
    text = report.render(example_before, limit=100)
    assert "dotenv-duplicate-key" in text
    assert "public-prefix-secret" in text


def test_render_limit(example_before):
    text = report.render(example_before, limit=3)
    assert "외 " in text


def test_render_plan(example_before):
    text = report.render(example_before)
    assert "고칠 순서" in text


def test_render_no_secret(example_before):
    assert_no_secret_text(report.render(example_before, limit=200), SECRET)


def test_json_is_parseable(example_before):
    data = json.loads(report.render_json(example_before))
    assert data["verdict"] == "보류"
    assert isinstance(data["findings"], list)
    assert data["counts"]["block"] > 0


def test_json_hides_secret(example_before):
    assert_no_secret_text(report.render_json(example_before), SECRET)


def test_json_meta_is_serialisable(example_before):
    data = json.loads(report.render_json(example_before))
    json.dumps(data)  # 집합이 남아 있으면 여기서 실패한다


def test_matrix_output(example_after):
    text = report.render_matrix(example_after)
    assert "키" in text.splitlines()[0]
    assert "DATABASE_URL" in text
    assert "필수" in text


def test_key_detail(example_after):
    text = report.render_key(example_after.project, "DATABASE_URL")
    assert "문서" in text or "example" in text
    assert "코드" in text


def test_key_detail_unknown(example_after):
    assert "찾지 못했습니다" in report.render_key(example_after.project, "NOPE_KEY")


def test_key_detail_masks(example_before):
    text = report.render_key(example_before.project, "STRIPE_SECRET_KEY")
    assert SECRET not in text


def test_store_render(example_after):
    text = report.render_store(example_after.project)
    assert "infisical" in text
    assert "DATABASE_URL" in text


def test_store_values_refused_notice(tmp_path):
    result = run(tmp_path, {}, store={"source": "vault", "keys": [{"key": "A", "value": "x"}]})
    assert "값이 들어 있습니다" in report.render_store(result.project)


def test_store_render_missing(tmp_path):
    result = run(tmp_path, {".env.example": "A=1\n"})
    assert "없습니다" in report.render_store(result.project)


def test_layers_render(example_after):
    text = report.render_layers(example_after.project)
    assert "example" in text
    assert "compose" in text


def test_rules_render_all():
    text = report.render_rules()
    assert "규칙 53종" in text
    for area in ("문법", "계약", "비밀", "배포", "저장소"):
        assert f"■ {area}" in text


def test_rules_render_area():
    text = report.render_rules("비밀")
    assert "public-prefix-secret" in text
    assert "dotenv-crlf" not in text


def test_explain_rule():
    text = report.render_rule("public-prefix-secret")
    assert "왜:" in text and "고치기:" in text and "근거:" in text


def test_explain_unknown_suggests():
    assert "없는 규칙" in report.render_rule("public-prefix")


def test_export_skeleton():
    text = report.render_export(["API_KEY", "NEXT_PUBLIC_TOKEN", "PORT"])
    assert "API_KEY=" in text
    assert "브라우저 번들" in text
    assert "비밀" in text


def test_compare_render(example_before, example_after):
    from env_guard.audit import compare
    text = report.render_compare(compare(example_before, example_after))
    assert "고치기 전 → 후" in text
    assert "해결된 것" in text


def test_finding_symbols():
    assert report.SYMBOL == {"block": "■", "warn": "▲", "info": "·"}
