"""명령줄 — MCP 없이 같은 판정·같은 지우기."""

from __future__ import annotations

import pytest

from photo_guard import cli


def run(capsys, *args) -> tuple[int, str]:
    code = cli.main(list(args))
    return code, capsys.readouterr().out


def test_check_needs_attention(gps_path, capsys):
    code, out = run(capsys, "check", str(gps_path))
    assert code == 2
    assert "판정 보류" in out


def test_check_clean_passes(clean_path, capsys):
    code, out = run(capsys, "check", str(clean_path))
    assert code == 0
    assert "판정 통과" in out


def test_check_severity_filter(gps_path, capsys):
    _, out = run(capsys, "check", str(gps_path), "--severity", "block")
    assert "gps-exif" in out
    assert "[참고]" not in out


def test_check_missing_file_exits_three(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["check", "/nope/none.jpg"])
    assert exc.value.code == 3


def test_where(gps_path, capsys):
    code, out = run(capsys, "where", str(gps_path))
    assert code == 0 and "37.500000" in out


def test_device(gps_path, capsys):
    _, out = run(capsys, "device", str(gps_path))
    assert "SN-0421-8877" in out


def test_thumb(gps_path, capsys):
    _, out = run(capsys, "thumb", str(gps_path))
    assert "썸네일" in out


def test_fields_limit(gps_path, capsys):
    _, out = run(capsys, "fields", str(gps_path), "--limit", "3")
    assert len([ln for ln in out.splitlines() if " = " in ln]) == 3


def test_plan_does_not_write(gps_path, tmp_path, capsys):
    out_path = tmp_path / "never.jpg"
    code, out = run(capsys, "plan", str(gps_path))
    assert code == 0 and "원본은 그대로" in out
    assert not out_path.exists()


def test_strip_and_compare(gps_path, tmp_path, capsys):
    out_path = tmp_path / "clean.jpg"
    code, out = run(capsys, "strip", str(gps_path), "--out", str(out_path))
    assert code == 0
    assert out_path.exists()
    assert "전 → 후" in out
    code2, out2 = run(capsys, "compare", str(gps_path), str(out_path))
    assert code2 == 0
    assert "위경도 EXIF + XMP → 없음" in out2


def test_strip_refuses_overwrite(gps_path, tmp_path, capsys):
    out_path = tmp_path / "exists.jpg"
    out_path.write_bytes(b"x")
    code, out = run(capsys, "strip", str(gps_path), "--out", str(out_path))
    assert code == 3


def test_strip_exif_only(gps_path, tmp_path, capsys):
    out_path = tmp_path / "exif-only.jpg"
    code, out = run(capsys, "strip", str(gps_path), "--out", str(out_path),
                    "--only", "exif", "--no-orientation")
    assert code == 2  # XMP 에 좌표가 남아 아직 '보류'
    _, check_out = run(capsys, "check", str(out_path))
    assert "gps-xmp" in check_out


def test_rules_lists_all(capsys):
    code, out = run(capsys, "rules")
    assert code == 0
    assert "규칙 48종" in out
    assert "gps-exif" in out


def test_rules_domain_filter(capsys):
    code, out = run(capsys, "rules", "--domain", "위치")
    assert code == 0
    assert "gps-exif" in out and "serial-number" not in out


def test_overview(capsys):
    code, out = run(capsys, "overview")
    assert code == 0
    assert "HEIC" in out


def test_missing_subcommand_exits_two():
    with pytest.raises(SystemExit) as exc:
        cli.main([])
    assert exc.value.code == 2


def test_unknown_subcommand_exits_two():
    with pytest.raises(SystemExit) as exc:
        cli.main(["nope"])
    assert exc.value.code == 2
