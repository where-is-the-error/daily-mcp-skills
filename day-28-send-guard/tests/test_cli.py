"""명령줄 — 종료 코드까지."""

from __future__ import annotations

import json

import pytest

from conftest import AFTER, BEFORE
from send_guard.cli import main


def run(capsys, *args):
    code = main(list(args))
    out, err = capsys.readouterr()
    return code, out, err


def test_check_before_is_hold(capsys):
    code, out, _err = run(capsys, "check", str(BEFORE))
    assert code == 2
    assert "판정 보류" in out and "점수 0/100" in out


def test_check_after_passes(capsys):
    code, out, _err = run(capsys, "check", str(AFTER))
    assert code == 0
    assert "판정 통과" in out and "점수 100/100" in out


def test_check_json(capsys):
    code, out, _err = run(capsys, "check", str(AFTER), "--json")
    payload = json.loads(out)
    assert code == 0
    assert payload["score"] == 100 and payload["verdict"] == "통과"
    assert payload["limits"]


def test_check_with_sender_ip(capsys):
    code, out, _err = run(capsys, "check", str(AFTER), "--ip", "198.51.100.9")
    assert code == 2 and "spf-sender-fail" in out


def test_domains(capsys):
    code, out, _err = run(capsys, "domains", str(AFTER))
    assert code == 0
    assert "SPF —" in out and "DMARC —" in out and "DKIM —" in out and "MX —" in out
    assert "google._domainkey.mochidental.kr" in out


def test_messages(capsys):
    code, out, _err = run(capsys, "messages", str(BEFORE))
    assert code == 2
    assert "reminder.eml" in out and "notice.eml" in out


def test_message_file(capsys):
    code, out, _err = run(capsys, "message", str(BEFORE / "emails" / "reminder.eml"))
    assert code == 2
    assert "msg-link-mismatch" in out and "정렬 —" in out


def test_single_domain_commands(capsys):
    records = str(BEFORE / "domain.json")
    code, out, _err = run(capsys, "spf", records, "--records", records)
    assert code == 2
    assert "include 사슬" in out and "include:mail.mochidental.kr (SPF 없음)" in out
    for command, needle in (("dmarc", "p=none"), ("dkim", "1024"),
                            ("mx", "mail.mochidental.kr")):
        code, out, _err = run(capsys, command, records, "--records", records)
        assert needle in out, (command, out)


def test_dkim_selectors(capsys):
    records = str(AFTER / "domain.json")
    code, out, _err = run(capsys, "dkim", records, "--records", records,
                          "--selectors", "google")
    assert "2048" in out


def test_address_command(capsys):
    code, out, _err = run(capsys, "address", "minsu@gmial.com")
    assert code == 1 and "addr-typo" in out
    code, out, _err = run(capsys, "address", "minsu@example.com")
    assert code == 0 and "걸린 것이 없습니다" in out


def test_lookalike_command(capsys):
    records = str(BEFORE / "domain.json")
    code, out, _err = run(capsys, "lookalike", records, "--records", records,
                          "--fuzzers", "tld", "--max-probe", "10")
    assert "변형 도메인" in out and code in (0, 1, 2)


def test_record_command(capsys):
    records = str(AFTER / "domain.json")
    code, out, _err = run(capsys, "record", "_dmarc.mochidental.kr", "TXT", "--records", records)
    assert code == 0 and "p=reject" in out
    code, out, _err = run(capsys, "record", "nothing.mochidental.kr", "TXT", "--records", records)
    assert code == 1 and "0개" in out
    code, out, _err = run(capsys, "record", "x", "SOA", "--records", records)
    assert code == 2


def test_rules_and_explain(capsys):
    code, out, _err = run(capsys, "rules")
    assert code == 0 and "규칙" not in out.splitlines()[0]
    assert "합계 88종" in out
    code, out, _err = run(capsys, "rules", "spf")
    assert "SPF —" in out
    code, out, _err = run(capsys, "explain", "dmarc-p-none")
    assert code == 0 and "고치기:" in out
    code, out, _err = run(capsys, "explain", "no-such-rule")
    assert code == 2 and "찾지 못했습니다" in out


def test_compare_command(capsys):
    code, out, _err = run(capsys, "compare", str(BEFORE), str(AFTER))
    assert code == 0
    assert "해결" in out and "0/100" in out and "100/100" in out


def test_overview(capsys):
    code, out, _err = run(capsys, "overview")
    assert code == 0 and "하지 않는 것" in out and "한계" in out


def test_missing_bundle(capsys):
    code, _out, err = run(capsys, "check", "no-such-dir")
    assert code == 2 and "오류" in err
