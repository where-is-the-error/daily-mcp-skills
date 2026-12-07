"""점수·판정·행렬·비교."""

from __future__ import annotations

from conftest import run
from env_guard.audit import WEIGHTS, audit, build_matrix, compare, score_of, verdict_of
from env_guard.model import Finding
from env_guard.project import load_project


def finding(severity: str) -> Finding:
    return Finding(rule="dotenv-empty-value", severity=severity, message="x")


def test_weights():
    assert WEIGHTS == {"block": 20, "warn": 6, "info": 1}


def test_score_empty():
    assert score_of([]) == 100


def test_score_penalties():
    assert score_of([finding("block")]) == 80
    assert score_of([finding("warn"), finding("info")]) == 93


def test_score_floor_zero():
    assert score_of([finding("block")] * 9) == 0


def test_verdict_order():
    assert verdict_of([]) == "통과"
    assert verdict_of([finding("info")]) == "통과"
    assert verdict_of([finding("warn")]) == "주의"
    assert verdict_of([finding("warn"), finding("block")]) == "보류"


def test_exit_codes(tmp_path):
    clean = run(tmp_path, {
        ".env.example": "A=1\n",
        ".env": "A=1\n",
        ".gitignore": ".env\n",
        "app.py": "import os\ndef f():\n    return os.getenv('A')\n",
    })
    assert clean.verdict == "통과" and clean.exit_code == 0


def test_warn_exit_code(tmp_path):
    result = run(tmp_path, {".env.example": "A=1 # 주석\n"})
    assert result.verdict in {"주의", "보류"} and result.exit_code in {1, 2}


def test_counts_match_findings(example_before):
    assert sum(example_before.counts.values()) == len(example_before.findings)


def test_matrix_has_all_columns(example_after):
    row = example_after.matrix["DATABASE_URL"]
    for label in ("문서", "로컬", "compose", "ConfigMap", "Secret", "워크로드", "저장소", "코드"):
        assert label in row


def test_matrix_marks_required(example_after):
    assert example_after.matrix["DATABASE_URL"]["코드"] == "필수"


def test_matrix_marks_absent(example_after):
    assert example_after.matrix["STRIPE_SECRET_KEY"]["ConfigMap"] == "·"


def test_matrix_marks_example(example_after):
    assert example_after.matrix["STRIPE_SECRET_KEY"]["문서"] == "예"


def test_matrix_public_prefix(example_before):
    assert example_before.matrix["NEXT_PUBLIC_STRIPE_SECRET_KEY"]["공개"] == "NEXT_PUBLIC_"


def test_required_and_unused(example_after):
    assert "DATABASE_URL" in example_after.required
    assert "SMTP_PASSWORD" not in example_after.required


def test_fix_plan_blocks_first(example_before):
    sev = [f.severity for f in example_before.fix_plan]
    assert sev == sorted(sev, key=lambda s: {"block": 0, "warn": 1, "info": 2}[s])
    assert len(example_before.fix_plan) <= 8


def test_compare_before_after(example_before, example_after):
    diff = compare(example_before, example_after)
    assert diff["before"]["score"] < diff["after"]["score"]
    assert diff["before"]["block"] > diff["after"]["block"]
    assert all(f.rule != "public-prefix-secret" for f in diff["added"])
    assert any(f.rule == "public-prefix-secret" for f in diff["fixed"])


def test_compare_identical():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "examples" / "after"
    left = audit(load_project(root))
    right = audit(load_project(root))
    diff = compare(left, right)
    assert diff["fixed"] == [] and diff["added"] == []


def test_matrix_keys_union(tmp_path):
    proj = load_project(_build(tmp_path, {".env.example": "A=1\nB=2\n",
                                          "app.py": "import os\nos.getenv('C')\n"}))
    matrix = build_matrix(proj)
    assert {"A", "B", "C"} <= set(matrix)


def _build(tmp_path, files):
    from conftest import build
    return build(tmp_path, files)


def test_usages_counted(example_before):
    assert len(example_before.project.usages) > 5


def test_summary_counts(tmp_path):
    from env_guard.project import counts
    proj = load_project(_build(tmp_path, {".env.example": "A=1\n", "app.py": "import os\nos.getenv('A')\n"}))
    c = counts(proj)
    assert c["layers"] == 1 and c["usages"] == 1
