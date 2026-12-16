"""명령줄 — 종료 코드가 판정을 그대로 말하는가."""

from __future__ import annotations

import json
import math

import pytest

from gpx_guard import cli

from conftest import gpx_text, straight

HOME = (37.5447, 127.0372)


def loop(n: int = 50, radius: float = 0.004):
    out = []
    for i in range(n):
        t = i / (n - 1)
        r = radius * abs(math.sin(math.pi * t))
        out.append((HOME[0] + r * math.sin(2 * math.pi * t),
                    HOME[1] + r * math.cos(2 * math.pi * t),
                    20.0, f"2026-01-01T07:{i // 60:02d}:{i % 60:02d}+09:00"))
    return out


@pytest.fixture()
def track(tmp_path):
    path = tmp_path / "ride.gpx"
    path.write_text(gpx_text(loop(), author_name="김병권", trk_name="집에서 출발"),
                    encoding="utf-8")
    return path


@pytest.fixture()
def clean(tmp_path):
    path = tmp_path / "clean.gpx"
    path.write_text(gpx_text([(37.5 + 0.01 * i, 127.0, 10, None) for i in range(5)],
                             creator="gpx-guard"), encoding="utf-8")
    return path


def test_check_pending_exit_code(track, capsys):
    code = cli.main(["check", str(track)])
    out = capsys.readouterr().out
    assert code == 2
    assert "판정 보류" in out


def test_check_clean_exit_code(clean, capsys):
    code = cli.main(["check", str(clean)])
    assert code in (0, 1)


def test_check_json(track, capsys):
    cli.main(["check", str(track), "--json"])
    data = json.loads(capsys.readouterr().out)
    assert data["verdict"] == "보류"
    assert data["findings"]


def test_check_area(track, capsys):
    cli.main(["check", str(track), "--area", "priv"])
    out = capsys.readouterr().out
    assert "priv-round-trip" in out


def test_check_measure(track, capsys):
    cli.main(["check", str(track), "--measure"])
    assert "거리" in capsys.readouterr().out


def test_check_privacy(track, capsys):
    cli.main(["check", str(track), "--privacy"])
    out = capsys.readouterr().out
    assert "왕복" in out


def test_check_home(track, capsys):
    cli.main(["check", str(track), "--home", "37.5447,127.0372"])
    assert "priv-home-near" in capsys.readouterr().out


def test_check_tz(track, capsys):
    cli.main(["check", str(track), "--tz", "Asia/Seoul"])
    assert "지역 시각" in capsys.readouterr().out


def test_check_bad_home(track):
    assert cli.main(["check", str(track), "--home", "abc"]) == 2


def test_check_missing_file(capsys):
    assert cli.main(["check", "/nope.gpx"]) == 2
    assert "오류" in capsys.readouterr().err


def test_scan(track, capsys):
    code = cli.main(["scan", str(track.parent)])
    out = capsys.readouterr().out
    assert code == 2
    assert "파일" in out


def test_scan_json(track, capsys):
    cli.main(["scan", str(track.parent), "--json"])
    data = json.loads(capsys.readouterr().out)
    assert data["summary"]["files"] >= 1


def test_scrub(track, tmp_path, capsys):
    out = tmp_path / "public.gpx"
    code = cli.main(["scrub", str(track), str(out), "--radius", "300", "--strip-time"])
    text = capsys.readouterr().out
    assert out.exists()
    assert "→" in text
    assert code in (2, 1, 0)


def test_scrub_json(track, tmp_path, capsys):
    out = tmp_path / "public.gpx"
    cli.main(["scrub", str(track), str(out), "--radius", "300", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert data["before"]["score"] <= data["after"]["score"]


def test_scrub_overwrite_refused(track, capsys):
    assert cli.main(["scrub", str(track), str(track)]) == 2
    assert "덮어쓸 수 없습니다" in capsys.readouterr().err


def test_scrub_radius_too_small(track, tmp_path, capsys):
    assert cli.main(["scrub", str(track), str(tmp_path / "o.gpx"), "--radius", "5"]) == 2


def test_scrub_simplify(track, tmp_path, capsys):
    out = tmp_path / "public.gpx"
    cli.main(["scrub", str(track), str(out), "--radius", "300", "--simplify", "20"])
    assert "단순화" in capsys.readouterr().out


def test_catalog(capsys):
    assert cli.main(["catalog"]) == 0
    assert "priv-round-trip" in capsys.readouterr().out


def test_catalog_area(capsys):
    cli.main(["catalog", "--area", "qual"])
    out = capsys.readouterr().out
    assert "qual-speed-spike" in out
    assert "priv-round-trip" not in out


def test_no_command_is_error(capsys):
    with pytest.raises(SystemExit):
        cli.main([])


def test_check_folder_with_one_file(tmp_path, capsys):
    folder = tmp_path / "one"
    folder.mkdir()
    (folder / "a.gpx").write_text(gpx_text(straight(10)), encoding="utf-8")
    assert cli.main(["check", str(folder)]) in (0, 1, 2)
    assert "판정" in capsys.readouterr().out


def test_check_folder_with_many_files(tmp_path, capsys):
    folder = tmp_path / "many"
    folder.mkdir()
    for i in range(2):
        (folder / f"{i}.gpx").write_text(gpx_text(straight(5)), encoding="utf-8")
    assert cli.main(["check", str(folder)]) == 2
    assert "scan" in capsys.readouterr().err


def test_scrub_writes_into_output_folder(track, tmp_path, capsys):
    out_dir = tmp_path / "public"
    out_dir.mkdir()
    cli.main(["scrub", str(track), str(out_dir), "--radius", "300"])
    assert (out_dir / "ride-public.gpx").exists()
