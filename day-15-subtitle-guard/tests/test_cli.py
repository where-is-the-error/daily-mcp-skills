"""명령줄 — 실제 파일로 끝까지 돌려 본다."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import ms_ts
from subtitle_guard.cli import main

ROOT = Path(__file__).resolve().parent.parent

CLEAN = "1\n00:00:01,000 --> 00:00:02,000\n오늘은 여기까지.\n"
BAD = ("1\n00:00:00,200 --> 00:00:01,000\n근데 이거 진짜 되는 거야?\n\n"
       "2\n00:00:01,000 --> 00:00:01,200\n아니\n\n"
       "3\n00:00:01,100 --> 00:00:03,000\n자막은 예쁘게 넣는 게 아니라 읽히게 넣는 거다\n")


def write(tmp_path: Path, text: str, name: str = "a.srt") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


class TestCheck:
    def test_clean_exit_zero(self, tmp_path, capsys):
        path = write(tmp_path, CLEAN)
        assert main(["check", str(path)]) == 0
        out = capsys.readouterr().out
        assert "통과" in out

    def test_bad_exit_two(self, tmp_path, capsys):
        path = write(tmp_path, BAD)
        assert main(["check", str(path), "--profile", "shorts"]) == 2
        out = capsys.readouterr().out
        assert "보류" in out

    def test_json_output(self, tmp_path, capsys):
        path = write(tmp_path, BAD)
        main(["check", str(path), "--profile", "shorts", "--json"])
        payload = json.loads(capsys.readouterr().out)
        assert payload["verdict"] == "보류"
        assert payload["profile"] == "shorts"
        assert payload["stats"]["cues"] == 3
        assert payload["findings"]

    def test_auto_profile(self, tmp_path, capsys):
        path = write(tmp_path, CLEAN)
        main(["check", str(path), "--json"])
        payload = json.loads(capsys.readouterr().out)
        assert payload["profile"] in ("film", "shorts", "vertical")
        assert payload["profile_reason"]

    def test_media_option(self, tmp_path, capsys):
        path = write(tmp_path, CLEAN)
        main(["check", str(path), "--media", "0.5", "--json"])
        payload = json.loads(capsys.readouterr().out)
        assert any(item["rule_id"] == "beyond-media" for item in payload["findings"])

    def test_scenes_option(self, tmp_path, capsys):
        path = write(tmp_path, CLEAN)
        scenes = tmp_path / "scenes.json"
        scenes.write_text('[{"start": 1.5, "end": 3.0, "text": "장면"}]', encoding="utf-8")
        main(["check", str(path), "--scenes", str(scenes), "--json"])
        payload = json.loads(capsys.readouterr().out)
        assert any(item["rule_id"] == "scene-cross" for item in payload["findings"])

    def test_missing_file(self, tmp_path, capsys):
        assert main(["check", str(tmp_path / "nope.srt")]) == 1
        assert "⚠️" in capsys.readouterr().err

    def test_unknown_profile(self, tmp_path, capsys):
        path = write(tmp_path, CLEAN)
        assert main(["check", str(path), "--profile", "cinema"]) == 1


class TestFix:
    def test_dry_run_writes_nothing(self, tmp_path, capsys):
        path = write(tmp_path, BAD)
        main(["fix", str(path), "--profile", "shorts"])
        out = capsys.readouterr().out
        assert "dry run" in out
        assert not (tmp_path / "a.fixed.srt").exists()

    def test_apply_writes_files(self, tmp_path, capsys):
        path = write(tmp_path, BAD)
        main(["fix", str(path), "--profile", "shorts", "--apply"])
        fixed = tmp_path / "a.fixed.srt"
        assert fixed.exists()
        assert (tmp_path / "a.fixed.changes.csv").exists()
        text = fixed.read_text(encoding="utf-8")
        assert "-->" in text
        assert "저장:" in capsys.readouterr().out

    def test_apply_custom_out(self, tmp_path):
        path = write(tmp_path, BAD)
        main(["fix", str(path), "--profile", "shorts", "--apply", "--out", str(tmp_path / "out.srt")])
        assert (tmp_path / "out.srt").exists()

    def test_fix_reports_comparison(self, tmp_path, capsys):
        path = write(tmp_path, BAD)
        main(["fix", str(path), "--profile", "shorts"])
        out = capsys.readouterr().out
        assert "전 → 후" in out
        assert "사라진 어절 0" in out

    def test_strip_markup(self, tmp_path):
        path = write(tmp_path, "1\n00:00:01,000 --> 00:00:02,000\n<i>가.</i>\n")
        main(["fix", str(path), "--strip-markup", "--apply"])
        assert "<i>" not in (tmp_path / "a.fixed.srt").read_text(encoding="utf-8")


class TestCompare:
    def test_compare(self, tmp_path, capsys):
        before = write(tmp_path, BAD, "b.srt")
        after = write(tmp_path, CLEAN, "a.srt")
        assert main(["compare", str(before), str(after), "--profile", "shorts"]) == 0
        out = capsys.readouterr().out
        assert "점수" in out

    def test_compare_with_scenes(self, tmp_path, capsys):
        before = write(tmp_path, CLEAN, "b.srt")
        after = write(tmp_path, CLEAN, "a.srt")
        scenes = tmp_path / "s.json"
        scenes.write_text('[{"start": 1.5, "end": 2.0}]', encoding="utf-8")
        main(["compare", str(before), str(after), "--scenes", str(scenes)])
        assert "점수" in capsys.readouterr().out


class TestStatic:
    def test_rules_lists_45(self, capsys):
        assert main(["rules"]) == 0
        assert "규칙 45종" in capsys.readouterr().out

    def test_overview(self, capsys):
        assert main(["overview"]) == 0
        assert "읽히는지" in capsys.readouterr().out


def test_module_entrypoint_runs(tmp_path):
    path = write(tmp_path, CLEAN)
    result = subprocess.run([sys.executable, "-m", "subtitle_guard.cli", "check", str(path)],
                            cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0
    assert "통과" in result.stdout
