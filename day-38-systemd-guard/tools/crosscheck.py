#!/usr/bin/env python3
"""독립 구현 대조 — systemd 자체 C 테스트 벡터 + Python configparser.

    python3 tools/crosscheck.py

1) systemd/systemd `src/test/test-parse-util.c` · `test-time-util.c` 의 실제 테스트 벡터로
   parse_boolean · parse_size(1024/1000) · parse_sec 를 하나하나 대조한다.
2) systemd/systemd 공식 units 63개를 Python 표준 `configparser` 로 다시 읽어
   (섹션, 지시어) 집합이 같은지 대조한다.

받은 파일은 tools/.cache/ 에만 둔다 (저장소에 안 넣음).
"""

from __future__ import annotations

import configparser
import json
import math
import re
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from systemd_guard import unitfile as U  # noqa: E402

CACHE = ROOT / "tools" / ".cache" / "crosscheck"
ORACLE_FILES = ["test-parse-util.c", "test-time-util.c"]

USEC_PER_SEC = 1_000_000
USEC_PER_MSEC = 1_000
USEC_PER_YEAR = 31557600 * USEC_PER_SEC
USEC_INFINITY = 2 ** 64 - 1


def gh(args: list[str]) -> str:
    result = subprocess.run(["gh", *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip()[:240])
    return result.stdout


def fetch_oracle(name: str) -> str:
    CACHE.mkdir(parents=True, exist_ok=True)
    local = CACHE / name
    if local.exists():
        return local.read_text(encoding="utf-8")
    raw = gh(["api", f"repos/systemd/systemd/contents/src/test/{name}",
              "-H", "Accept: application/vnd.github.raw"])
    local.write_text(raw, encoding="utf-8")
    return raw


def sections_of(text: str) -> dict:
    """C 파일의 TEST(이름) { … } 블록을 이름으로 뽑는다."""
    out: dict[str, str] = {}
    for match in re.finditer(r"TEST\((\w+)\)\s*\{", text):
        name = match.group(1)
        start = match.end()
        depth = 1
        i = start
        while i < len(text) and depth > 0:
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
            i += 1
        out[name] = text[start:i - 1]
    return out


def check_boolean(c_text: str) -> dict:
    block = sections_of(c_text).get("parse_boolean", "")
    ok = bad = 0
    mismatches: list[str] = []
    for m in re.finditer(r'ASSERT_(OK_EQ|OK_ZERO|FAIL)\(parse_boolean\("([^"]*)"\)(?:, (\d+))?\)', block):
        kind, value, eq = m.group(1), m.group(2), m.group(3)
        expected = None if kind == "FAIL" else (int(eq) if kind == "OK_EQ" else 0)
        got = U.parse_boolean(value)
        got_i = None if got is None else int(got)
        if got_i == expected:
            ok += 1
        else:
            bad += 1
            mismatches.append(f"{value!r} expected={expected} got={got}")
    return {"ok": ok, "bad": bad, "mismatches": mismatches[:10]}


def _eval_c(expr: str) -> int:
    safe = re.sub(r"\b(\d+)[UuLl]+\b", r"\1", expr)
    return int(eval(safe, {"__builtins__": {}}, {
        "USEC_PER_SEC": USEC_PER_SEC, "USEC_PER_MSEC": USEC_PER_MSEC,
        "USEC_PER_YEAR": USEC_PER_YEAR, "USEC_INFINITY": USEC_INFINITY,
    }))


def check_sec(c_text: str) -> dict:
    block = sections_of(c_text).get("parse_sec", "")
    ok = bad = 0
    mismatches: list[str] = []
    pending: str | None = None
    for raw_line in block.splitlines():
        line = raw_line.strip()
        m_ok = re.search(r'ASSERT_OK\(parse_sec\("([^"]*)", &u\)\)', line)
        m_fail = re.search(r'ASSERT_FAIL\(parse_sec\("([^"]*)", &u\)\)', line)
        m_eq = re.search(r"ASSERT_EQ\(u, (.+)\);", line)
        if m_ok:
            pending = m_ok.group(1)
        elif m_fail:
            value = m_fail.group(1)
            if U.parse_sec(value) is None:
                ok += 1
            else:
                bad += 1
                mismatches.append(f"should fail {value!r} got {U.parse_sec(value)}")
        elif m_eq and pending is not None:
            expr = m_eq.group(1).split("/*")[0].strip()
            expected = _eval_c(expr)
            got = U.parse_sec(pending)
            if got is None:
                bad += 1
                mismatches.append(f"should ok {pending!r} got None")
            elif expected == USEC_INFINITY:
                if math.isinf(got):
                    ok += 1
                else:
                    bad += 1
                    mismatches.append(f"{pending!r} expected infinity got {got}")
            elif math.isinf(got):
                bad += 1
                mismatches.append(f"{pending!r} expected {expected} got inf")
            else:
                got_usec = got * USEC_PER_SEC
                if abs(got_usec - expected) <= 1.0:
                    ok += 1
                else:
                    bad += 1
                    mismatches.append(f"{pending!r} expected {expected}us got {got_usec:.1f}us")
            pending = None
    return {"ok": ok, "bad": bad, "mismatches": mismatches[:10]}


def check_size(c_text: str) -> dict:
    blocks = sections_of(c_text)
    out: dict[str, dict] = {}
    for test_name, base in (("parse_size_iec", 1024), ("parse_size_si", 1000)):
        block = blocks.get(test_name, "")
        ok = bad = 0
        mismatches: list[str] = []
        pending: str | None = None
        for raw_line in block.splitlines():
            line = raw_line.strip()
            m_err = re.search(r'ASSERT_ERROR\(parse_size\("([^"]*)", \d+, &bytes\), \w+\)', line)
            m_zero = re.search(r'ASSERT_OK_ZERO\(parse_size\("([^"]*)", \d+, &bytes\)\)', line)
            m_eq = re.search(r"ASSERT_EQ\(bytes, (.+)\);", line)
            if m_err:
                value = m_err.group(1)
                if U.parse_size(value, base) is None:
                    ok += 1
                else:
                    bad += 1
                    mismatches.append(f"{value!r} should fail got {U.parse_size(value, base)}")
            elif m_zero:
                pending = m_zero.group(1)
            elif m_eq and pending is not None:
                expr = m_eq.group(1).split("/*")[0].strip()
                expected = int(eval(expr.replace("ULL", ""), {"__builtins__": {}}, {}))
                got = U.parse_size(pending, base)
                if got == expected:
                    ok += 1
                else:
                    bad += 1
                    mismatches.append(f"{pending!r} expected {expected} got {got}")
                pending = None
        out[test_name] = {"ok": ok, "bad": bad, "mismatches": mismatches[:10]}
    return out


def logical_lines(text: str) -> list[str]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if text.startswith("\ufeff"):
        text = text[1:]
    raw = text.split("\n")

    def odd_backslash(line: str) -> bool:
        count = 0
        for ch in reversed(line):
            if ch == "\\":
                count += 1
            else:
                break
        return count % 2 == 1

    out: list[str] = []
    idx = 0
    while idx < len(raw):
        line = raw[idx]
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", ";")):
            idx += 1
            continue
        buf = line
        while odd_backslash(buf):
            buf = buf[:-1] + " "
            idx += 1
            while idx < len(raw) and raw[idx].strip().startswith(("#", ";")):
                idx += 1
            if idx >= len(raw):
                break
            buf += raw[idx]
        out.append(buf)
        idx += 1
    return out


def configparser_pairs(text: str) -> tuple[set[tuple[str, str]], bool]:
    parser = configparser.RawConfigParser(strict=False, delimiters=("=",),
                                          comment_prefixes=("#", ";"),
                                          interpolation=None)
    parser.optionxform = str  # type: ignore[assignment]
    try:
        parser.read_string("\n".join(logical_lines(text)))
    except configparser.Error:
        return set(), False
    pairs: set[tuple[str, str]] = set()
    for section in parser.sections():
        for key in parser.options(section):
            pairs.add((section, key))
    return pairs, True


def fetch_official_units() -> list[tuple[str, str]]:
    cache_file = CACHE / "official-units.json"
    if cache_file.exists():
        return [(n, t) for n, t in json.loads(cache_file.read_text(encoding="utf-8"))]
    items = json.loads(gh(["api", "repos/systemd/systemd/contents/units"]))
    out: list[tuple[str, str]] = []
    for item in items:
        if item["name"].endswith(".service") and item.get("type") == "file":
            text = gh(["api", f"repos/systemd/systemd/git/blobs/{item['sha']}",
                       "-H", "Accept: application/vnd.github.raw"])
            out.append((item["name"], text))
    CACHE.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def check_configparser(units: list[tuple[str, str]]) -> dict:
    matched = 0
    mismatched: list[str] = []
    pairs_total = 0
    for name, text in units:
        ours = {(d.section, d.key) for d in U.parse_unit_text(text, source=name).directives}
        cp, ok = configparser_pairs(text)
        if not ok:
            mismatched.append(f"{name}: configparser parse error (skip)")
            continue
        pairs_total += len(ours)
        if ours == cp:
            matched += 1
        else:
            mismatched.append(f"{name}: ours-cp={sorted(ours - cp)[:3]} cp-ours={sorted(cp - ours)[:3]}")
    return {"files": len(units), "matched": matched, "pairs": pairs_total,
            "mismatches": mismatched[:10]}


def main() -> int:
    started = time.perf_counter()
    parse_c = fetch_oracle("test-parse-util.c")
    time_c = fetch_oracle("test-time-util.c")
    report = {
        "date": "2026-12-24 KST",
        "oracle": "systemd/systemd src/test/test-parse-util.c · test-time-util.c",
        "parse_boolean": check_boolean(parse_c),
        "parse_size": check_size(parse_c),
        "parse_sec": check_sec(time_c),
    }
    print("parse_boolean:", report["parse_boolean"]["ok"], "ok ·",
          report["parse_boolean"]["bad"], "bad")
    for name in ("parse_size_iec", "parse_size_si"):
        s = report["parse_size"][name]
        print(f"{name}: {s['ok']} ok · {s['bad']} bad")
    print("parse_sec:", report["parse_sec"]["ok"], "ok ·", report["parse_sec"]["bad"], "bad")

    units = fetch_official_units()
    report["configparser"] = check_configparser(units)
    print(f"configparser: {report['configparser']['matched']}/{report['configparser']['files']} 파일 일치 · "
          f"(섹션,지시어) {report['configparser']['pairs']}쌍")
    report["elapsed_s"] = round(time.perf_counter() - started, 2)

    out = ROOT / "work" / "crosscheck.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    bad = (report["parse_boolean"]["bad"] + report["parse_sec"]["bad"]
           + report["parse_size"]["parse_size_iec"]["bad"]
           + report["parse_size"]["parse_size_si"]["bad"])
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
