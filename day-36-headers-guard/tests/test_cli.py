"""CLI — check · csp · hsts · cookies · frame · cors · fix · compare · rules · explain · overview."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from headers_guard import cli

ROOT = Path(__file__).resolve().parents[1]
BEFORE = str(ROOT / "examples/before/headers-bad.txt")
AFTER = str(ROOT / "examples/after/headers-good.txt")
CTX = ["--host", "shop.example.com", "--scheme", "https", "--origin", "https://app.example.com",
       "--now", "2026-12-22T00:00:00Z"]


def _run(argv, capsys):
    code = cli.main(argv)
    out = capsys.readouterr()
    return code, out.out, out.err


def test_check_before_text_and_json(capsys):
    code, out, _ = _run(["check", BEFORE] + CTX, capsys)
    assert code == 0
    assert "점수 0/100 · 판정 보류" in out and "[CSP]" in out and "한계:" in out
    code, out, _ = _run(["check", BEFORE, "--json"] + CTX, capsys)
    data = json.loads(out)
    assert data["score"] == 0 and data["verdict"] == "hold"


def test_check_after_is_100(capsys):
    code, out, _ = _run(["check", AFTER, "--limit", "3"] + CTX, capsys)
    assert code == 0
    assert "점수 100/100 · 판정 통과" in out and "걸린 것이 없습니다" in out


def test_csp_and_directive(capsys):
    code, out, _ = _run(["csp", BEFORE] + CTX, capsys)
    assert code == 0 and "집행 정책 1개" in out
    code, out, _ = _run(["csp", BEFORE, "--directive", "script-src"] + CTX, capsys)
    assert code == 0 and "지시어 script-src" in out and "결론:" in out


def test_hsts_cookies_frame_cors(capsys):
    code, out, _ = _run(["hsts", BEFORE] + CTX, capsys)
    assert code == 0 and "max-age 300초" in out
    code, out, _ = _run(["cookies", BEFORE] + CTX, capsys)
    assert code == 0 and "session_id" in out and "abc123" not in out and "cookie-missing-secure" in out
    code, out, _ = _run(["frame", BEFORE] + CTX, capsys)
    assert code == 0 and "ALLOW-FROM" in out
    code, out, _ = _run(["cors", BEFORE] + CTX, capsys)
    assert code == 0 and "Access-Control-Allow-Origin: *" in out


def test_fix_and_compare(tmp_path, capsys):
    out_file = tmp_path / "fixed.txt"
    code, out, _ = _run(["fix", BEFORE, "--out", str(out_file)] + CTX, capsys)
    assert code == 0 and "판정 보류 →" in out and out_file.exists()
    after_csp = next(line.split(": ", 1)[1] for line in Path(AFTER).read_text().splitlines()
                     if line.startswith("Content-Security-Policy:"))
    out2 = tmp_path / "fixed2.txt"
    code, out, _ = _run(["fix", BEFORE, "--out", str(out2), "--csp", after_csp] + CTX, capsys)
    assert code == 0 and "판정 보류 → 통과" in out
    code, out, _ = _run(["compare", BEFORE, str(out2)] + CTX, capsys)
    assert code == 0 and "after 100/100 통과" in out and "해결" in out


def test_fix_csp_file_and_error(tmp_path, capsys):
    csp_file = tmp_path / "csp.txt"
    after_csp = next(line.split(": ", 1)[1] for line in Path(AFTER).read_text().splitlines()
                     if line.startswith("Content-Security-Policy:"))
    csp_file.write_text(after_csp, encoding="utf-8")
    out = tmp_path / "f.txt"
    code, _, _ = _run(["fix", BEFORE, "--out", str(out), "--csp-file", str(csp_file)] + CTX, capsys)
    assert code == 0 and out.exists()
    code, out_txt, err = _run(["fix", "/no/such/file.txt", "--out", str(tmp_path / "x.txt")], capsys)
    assert code == 2 and "오류:" in err and out_txt == ""


def test_rules_and_explain(capsys):
    code, out, _ = _run(["rules", "--group", "cookie"], capsys)
    assert code == 0 and "cookie-missing-secure" in out and "규칙 116개" in out
    code, out, _ = _run(["explain", "csp-unsafe-inline-script"], capsys)
    assert code == 0 and "OWASP A03:2021 Injection" in out and "괜찮은 조건:" in out
    code, out, err = _run(["explain", "nope"], capsys)
    assert code == 2 and "그런 규칙이 없습니다" in err


def test_overview_and_subprocess_invocation():
    result = subprocess.run([sys.executable, "-m", "headers_guard.cli", "overview"],
                            cwd=str(ROOT), capture_output=True, text=True, check=False)
    assert result.returncode == 0
    assert "headers-guard" in result.stdout and "한계:" in result.stdout
