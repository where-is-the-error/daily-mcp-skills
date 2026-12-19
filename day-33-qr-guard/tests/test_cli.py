"""CLI — check · fix · build · probe · decode · print · scan · rules · explain · payload."""

from __future__ import annotations

import json

from qr_guard import cli


def _run(capsys, argv):
    code = cli.main(argv)
    out = capsys.readouterr()
    return code, out.out, out.err


def test_check_text_and_json(make_image, capsys):
    path = make_image("https://ex.kr", ecc="Q")
    code, out, _ = _run(capsys, ["check", str(path), "--no-probe", "--limit", "3"])
    assert code == 0
    assert "100/100" in out and "한계:" in out
    code, out, _ = _run(capsys, ["check", str(path), "--json"])
    data = json.loads(out)
    assert data["verdict"] == "pass" and data["geometry"]["found"] is True


def test_check_bad_image_with_width(make_image, capsys):
    path = make_image("https://ex.kr/show", ecc="L", scale=2, border=0)
    code, out, _ = _run(capsys, ["check", str(path), "--width-mm", "50"])
    assert code == 0
    assert "보류" in out and "인쇄" in out


def test_fix_command(make_image, tmp_path, capsys):
    path = make_image("https://ex.kr/show", ecc="L", scale=2, border=0)
    out_path = tmp_path / "fixed.png"
    code, out, _ = _run(capsys, ["fix", str(path), "--out", str(out_path)])
    assert code == 0 and out_path.exists()
    assert "내용 보존: O" in out


def test_build_payload_and_typed(make_image, tmp_path, capsys):
    out_path = tmp_path / "built.png"
    code, out, _ = _run(capsys, ["build", "--payload", "https://ex.kr", "--out", str(out_path),
                                 "--ecc", "Q", "--verbose"])
    assert code == 0 and out_path.exists()
    assert "만든 파일" in out and "100/100" in out

    wifi_path = tmp_path / "wifi.png"
    code, out, _ = _run(capsys, ["build", "--type", "wifi", "--params", '{"ssid": "x", "password": "12345678"}',
                                 "--out", str(wifi_path), "--verbose"])
    assert code == 0 and "보류" not in out or "주의" in out


def test_build_requires_payload(capsys, tmp_path):
    code, _, err = _run(capsys, ["build", "--out", str(tmp_path / "x.png")])
    assert code == 2 and "필요" in err


def test_probe_decode_print_commands(make_image, capsys):
    path = make_image("https://ex.kr", ecc="Q")
    code, out, _ = _run(capsys, ["probe", str(path), "--width-mm", "50"])
    assert code == 0 and "카메라 시험" in out and "인쇄 폭 50mm" in out
    code, out, _ = _run(capsys, ["decode", str(path)])
    assert code == 0 and "격자 판독 O" in out and "종류 url" in out
    code, out, _ = _run(capsys, ["print", str(path)])
    assert code == 0 and "300DPI" in out


def test_rules_and_explain(capsys):
    code, out, _ = _run(capsys, ["rules", "--group", "quiet"])
    assert code == 0 and "quiet-zone-missing" in out and "규칙 64개" in out
    code, out, _ = _run(capsys, ["explain", "ecc-l"])
    assert code == 0 and "정정 수준" in out
    code, _, err = _run(capsys, ["explain", "nope"])
    assert code == 2 and "없습니다" in err


def test_scan_directory(make_image, tmp_path, capsys):
    make_image("https://ex.kr", ecc="Q", name="a.png")
    make_image("http://bit.ly/x", ecc="L", scale=2, border=0, name="b.png")
    code, out, _ = _run(capsys, ["scan", str(tmp_path), "--no-probe"])
    assert code == 0
    assert "a.png" in out and "b.png" in out and "pass" in out and "hold" in out


def test_scan_empty_directory(tmp_path, capsys):
    code, out, _ = _run(capsys, ["scan", str(tmp_path)])
    assert code == 1 and "이미지가 없습니다" in out


def test_payload_command(capsys):
    code, out, _ = _run(capsys, ["payload", "http://bit.ly/x?utm_source=a"])
    assert code == 0 and "종류 url" in out and "shortener" in out
