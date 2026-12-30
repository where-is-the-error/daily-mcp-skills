"""CPE 2.3 formatted string 검사."""

from __future__ import annotations

import pytest

from sbom_guard.cpe import check_cpe, parse_cpe, split_cpe


def test_valid_cpe():
    s = "cpe:2.3:a:expressjs:express:4.17.1:*:*:*:*:*:*:*"
    ok, why = check_cpe(s)
    assert ok, why
    p = parse_cpe(s)
    assert p["part"] == "a" and p["vendor"] == "expressjs" and p["version"] == "4.17.1"


def test_cpe_22_format_rejected():
    ok, why = check_cpe("cpe:/a:expressjs:express:4.17.1")
    assert not ok and "13칸" in why


def test_escape_colon():
    fields = split_cpe("cpe:2.3:a:ven\\:dor:prod:1.0:*:*:*:*:*:*:*")
    assert len(fields) == 13 and fields[3] == "ven\\:dor"


@pytest.mark.parametrize("bad", [
    "",
    "cpe:2.2:a:v:p:1.0:*:*:*:*:*:*:*",
    "cpe:2.3:x:v:p:1.0:*:*:*:*:*:*:*",
    "cpe:2.3:a::p:1.0:*:*:*:*:*:*:*",
    "cpe:2.3:a:v:p:1.0:*:*:*:*:*:*",
    "cpe:2.3:a:v:p:1.0:*:*:*:*:*:*:* extra",
])
def test_bad_cpe(bad):
    ok, _ = check_cpe(bad)
    assert not ok
