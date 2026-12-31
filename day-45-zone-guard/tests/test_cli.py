import json

from helpers import EXAMPLES

BEFORE = str(EXAMPLES / "before" / "example.com.zone")
AFTER = str(EXAMPLES / "after" / "example.com.zone")


def run(capsys, *argv):
    from zone_guard.cli import main
    code = main(list(argv))
    out = capsys.readouterr().out
    return code, out


def test_check_exit_codes(capsys):
    code, out = run(capsys, "check", BEFORE)
    assert code == 2 and "0/100" in out and "판정 보류" in out
    code, out = run(capsys, "check", AFTER)
    assert code == 0 and "100/100" in out and "판정 통과" in out


def test_check_json(capsys):
    code, out = run(capsys, "check", BEFORE, "--json")
    data = json.loads(out)
    assert code == 2 and data["score"] == 0 and data["verdict"] == "hold"
    assert data["counts"] == {"block": 22, "warn": 38, "note": 6, "hold": 0}
    assert len(data["findings"]) == 66
    assert data["findings"][0]["severity"] == "block" and data["findings"][0]["title"]


def test_check_areas_and_grouped(capsys):
    code, out = run(capsys, "check", BEFORE, "--areas")
    assert "## 영역" in out and "addr" in out and "dnssec" in out
    code, out = run(capsys, "check", BEFORE, "--grouped", "--limit", "5")
    assert "×" in out and "나머지 규칙" in out


def test_check_area_and_severity_filter(capsys):
    code, out = run(capsys, "check", BEFORE, "--area", "txt", "--severity", "block", "--limit", "50")
    assert "mail-spf-multiple" in out and "caa-flags-invalid" not in out


def test_catalog_and_explain(capsys):
    code, out = run(capsys, "catalog")
    assert code == 0 and "규칙 176종" in out and "dnssec" in out
    code, out = run(capsys, "catalog", "--area", "addr")
    assert "addr-ipv6-noncanonical" in out and "name-uppercase" not in out
    assert run(capsys, "catalog", "--area", "nope")[0] == 1
    code, out = run(capsys, "explain", "caa-flags-invalid")
    assert code == 0 and "영역: caa" in out and "심각도: block" in out
    assert run(capsys, "explain", "nope")[0] == 1


def test_overview_and_file(capsys):
    code, out = run(capsys, "overview")
    assert code == 0 and "zone-guard" in out and "하지 않는 것" in out
    code, out = run(capsys, "file", BEFORE)
    assert "기본 TTL 3600" in out and "타입:" in out and "$ORIGIN" in out


def test_records(capsys):
    code, out = run(capsys, "records", AFTER, "--type", "A")
    assert code == 0 and "203.0.113.20" in out and "SOA" not in out
    code, out = run(capsys, "records", AFTER, "--limit", "2")
    assert "나머지" in out


def test_area_reports(capsys):
    for cmd, token in (("mail", "mail-spf-multiple"), ("dnssec", "ds-digest-length"),
                       ("delegation", "deleg-ns-single"), ("ttl", "ttl-rrset-mixed")):
        code, out = run(capsys, cmd, BEFORE)
        assert code == 0 and token in out, (cmd, out[:200])


def test_name_and_ttlvalue(capsys):
    code, out = run(capsys, "name", "WWW", "--origin", "example.com.")
    assert code == 0 and "www.example.com." in out and "문제 없음" in out
    code, out = run(capsys, "name", "bad$name.example.com.")
    assert code == 0 and "name-label-illegal-char" in out
    code, out = run(capsys, "name", "www")
    assert code == 1 and "오류" in out
    code, out = run(capsys, "ttlvalue", "1h30m")
    assert code == 0 and "5400" in out
    assert run(capsys, "ttlvalue", "abc")[0] == 1


def test_fix_command(capsys, tmp_path):
    out_path = tmp_path / "fixed.zone"
    code, out = run(capsys, "fix", BEFORE, "--out", str(out_path))
    assert code == 0 and "고쳤습니다" in out and "자동 수정 7건" in out
    assert out_path.is_file()
    # 두 번째는 이미 있어서 거부
    code, out = run(capsys, "fix", BEFORE, "--out", str(out_path))
    assert code == 1 and "오류" in out


def test_compare_and_diff(capsys):
    code, out = run(capsys, "compare", BEFORE, AFTER)
    assert code == 0 and "점수 0 → 100" in out and "해결 55종" in out
    code, out = run(capsys, "diff", BEFORE, AFTER)
    assert code == 0 and "추가" in out and "삭제" in out


def test_missing_file_returns_error(capsys):
    code, out = run(capsys, "check", "/nonexistent/zone.file")
    assert code == 1 and "오류" in out
