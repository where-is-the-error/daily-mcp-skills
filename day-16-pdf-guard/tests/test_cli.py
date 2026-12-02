"""명령줄 — 종료 코드까지 계약의 일부다 (2 = 보류, 3 = 오류)."""

from __future__ import annotations

import json

import pytest

from pdf_guard.cli import main

from conftest import CLEAN, LEAK, REPORT


def run(*argv: str) -> int:
    return main(list(argv))


class TestCheck:
    def test_leak_exits_2(self, capsys):
        assert run("check", str(LEAK)) == 2
        out = capsys.readouterr().out
        assert "판정 보류" in out
        assert "규칙 36종" in out

    def test_clean_exits_0(self, capsys):
        assert run("check", str(REPORT)) == 0
        assert "판정 통과" in capsys.readouterr().out

    def test_json(self, capsys):
        assert run("check", str(LEAK), "--json") == 2
        payload = json.loads(capsys.readouterr().out)
        assert payload["score"] == 0
        assert payload["verdict"] == "보류"
        assert payload["pages"] == 2
        assert len(payload["hidden"]) == 3
        assert payload["counts"] == {"block": 5, "warn": 6, "info": 6}
        assert {finding["rule_id"] for finding in payload["findings"]}

    def test_severity_block(self, capsys):
        run("check", str(LEAK), "--severity", "block")
        out = capsys.readouterr().out
        assert "[막음]" in out
        assert "[주의]" not in out

    def test_no_deep(self, capsys):
        run("check", str(LEAK), "--no-deep")
        out = capsys.readouterr().out
        assert "막음 2" in out

    def test_pages_option(self, capsys):
        run("check", str(LEAK), "--pages", "1")
        assert "앞 1쪽만 봄" in capsys.readouterr().out


class TestLists:
    def test_hidden(self, capsys):
        assert run("hidden", str(LEAK)) == 0
        assert "덮인 글자 후보 3곳" in capsys.readouterr().out

    def test_secrets(self, capsys):
        run("secrets", str(LEAK))
        out = capsys.readouterr().out
        assert "주민등록번호 모양" in out
        assert "900101-1234567" not in out

    def test_rules(self, capsys):
        run("rules")
        out = capsys.readouterr().out
        assert "규칙 41종" in out
        assert "hidden-box-text" in out

    def test_rules_explain(self, capsys):
        run("rules", "--explain", "white-text")
        assert "흰 글자" in capsys.readouterr().out

    def test_rules_json(self, capsys):
        run("rules", "--json")
        rows = json.loads(capsys.readouterr().out)
        assert len(rows) == 41
        assert all({"id", "title", "severity", "group", "checks", "fine_when"} <= set(row)
                   for row in rows)


class TestRedact:
    def test_dry_run_writes_nothing(self, tmp_path, capsys):
        out = tmp_path / "x.pdf"
        assert run("redact", str(LEAK), "--out", str(out)) == 0
        text = capsys.readouterr().out
        assert "dry run" in text
        assert "지울 자리 4곳" in text
        assert not out.exists()

    def test_apply(self, tmp_path, capsys):
        out = tmp_path / "fixed.pdf"
        assert run("redact", str(LEAK), "--out", str(out), "--apply") == 0
        text = capsys.readouterr().out
        assert out.exists()
        assert "저장:" in text
        assert "남은 글자 0" in text
        assert "첨부 1개 버림" in text

    def test_apply_contact(self, tmp_path, capsys):
        out = tmp_path / "fixed.pdf"
        run("redact", str(LEAK), "--out", str(out), "--contact", "--apply")
        assert "지울 자리 5곳" in capsys.readouterr().out

    def test_keep_flags(self, tmp_path, capsys):
        out = tmp_path / "kept.pdf"
        run("redact", str(LEAK), "--out", str(out), "--keep-metadata", "--keep-attachments",
            "--apply")
        text = capsys.readouterr().out
        assert "메타데이터 그대로" in text
        assert "첨부 0개 버림" in text

    def test_nothing_to_do(self, tmp_path, capsys):
        out = tmp_path / "clean.pdf"
        assert run("redact", str(REPORT), "--out", str(out), "--apply") == 0
        assert "지울 자리가 없어" in capsys.readouterr().out
        assert not out.exists()

    def test_refuses_same_path(self, capsys):
        assert run("redact", str(LEAK), "--out", str(LEAK), "--apply") == 3
        assert "같은 경로" in capsys.readouterr().err


class TestOther:
    def test_compare(self, capsys):
        assert run("compare", str(LEAK), str(CLEAN)) == 0
        text = capsys.readouterr().out
        assert "전 → 후" in text
        assert "점수 0 → 76" in text

    def test_render(self, tmp_path, capsys):
        assert run("render", str(LEAK), "--page", "2", "--dpi", "72", "--out-dir", str(tmp_path)) == 0
        text = capsys.readouterr().out
        assert "저장:" in text
        assert list(tmp_path.glob("*.png"))

    def test_render_bad_page(self, tmp_path, capsys):
        assert run("render", str(LEAK), "--page", "99", "--out-dir", str(tmp_path)) == 3
        assert "⚠️" in capsys.readouterr().err

    def test_missing_file(self, capsys):
        assert run("check", "없는파일.pdf") == 3
        assert "⚠️" in capsys.readouterr().err

    def test_not_a_pdf(self, tmp_path, capsys):
        path = tmp_path / "a.txt"
        path.write_text("글", encoding="utf-8")
        assert run("check", str(path)) == 3

    def test_no_command(self):
        with pytest.raises(SystemExit):
            run()
