#!/usr/bin/env python3
"""실측 — 공개 자료로 이 도구를 재 본다. (파일은 저장소에 넣지 않는다)

    python3 tools/measure.py labeled     # regexploit 테스트 코퍼스로 정적 후보 vs 실제 폭발
    python3 tools/measure.py corpus      # 공개 저장소 4곳의 정규식을 AST 로 뽑아 판정
    python3 tools/measure.py crosscheck  # regexploit 과 판정 대조
    python3 tools/measure.py all         # 위 셋 + work/measure-report.json

내려받는 것:
  · doyensec/regexploit 의 tests/test_redos.py — ReDoS 라벨이 붙은 패턴 모음 (Apache-2.0)
  · django/django · psf/requests · pallets/werkzeug · pypa/pip — 실제 코드의 정규식
`pip install regexploit` 로 독립 도구를 함께 쓴다(대조용, 코드 복사 없음).
"""

from __future__ import annotations

import argparse
import ast as pyast
import json
import re
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from regex_guard import ast, measure, model, risk, rules, witness  # noqa: E402
from regex_guard.model import PatternUnit  # noqa: E402

CACHE = ROOT / "work"
CACHE.mkdir(exist_ok=True)
TMP = Path("/workspace/.tmp-d26")
CUTOFF = 0.2


def log(*args) -> None:
    print(*args, flush=True)


# ── ① 라벨 코퍼스 (regexploit 테스트) ─────────────────────────────────────
def fetch_regexploit_tests() -> Path:
    target = TMP / "test_redos.py"
    if not target.exists():
        TMP.mkdir(parents=True, exist_ok=True)
        url = "https://raw.githubusercontent.com/doyensec/regexploit/master/tests/test_redos.py"
        subprocess.run(["curl", "-sL", url, "-o", str(target)], check=True)
    return target


def labeled_patterns() -> list[tuple[str, int, bool]]:
    """(패턴, 플래그, regexploit 이 취약하다고 보는가) — 테스트 파일의 함수별 기대값.

    각 테스트 함수는 `find_redos(...)` 결과를 검사한다. `len(...) == 0` 이면
    regexploit 기준 '취약하지 않음', 그 밖의 단언은 '취약'으로 읽는다.
    """
    tree = pyast.parse(fetch_regexploit_tests().read_text(encoding="utf-8"))
    out: list[tuple[str, int, bool]] = []
    for node in pyast.walk(tree):
        if not isinstance(node, pyast.FunctionDef) or not node.name.startswith("test_"):
            continue
        source = pyast.get_source_segment(fetch_regexploit_tests().read_text(encoding="utf-8"), node) or ""
        calls = [n for n in pyast.walk(node) if isinstance(n, pyast.Call)
                 and getattr(n.func, "id", "") == "find_redos"]
        if not calls:
            continue
        pattern = None
        for call in calls:
            if call.args and isinstance(call.args[0], pyast.Constant) and isinstance(call.args[0].value, str):
                pattern = call.args[0].value
                break
        if pattern is None:
            continue
        flags = 0
        if "re.IGNORECASE" in source:
            flags |= re.IGNORECASE
        if "re.ASCII" in source:
            flags |= re.ASCII
        safe = ("== 0" in source and "len(" in source)
        out.append((pattern, flags, not safe))
    unique: dict[tuple[str, int], bool] = {}
    for pattern, flags, vulnerable in out:
        key = (pattern, flags)
        unique[key] = unique.get(key, False) or vulnerable
    return [(p, f, v) for (p, f), v in unique.items()]


def regexploit_verdict(pattern: str, flags: int) -> bool | None:
    try:
        from regexploit.ast.sre import SreOpParser
        from regexploit.redos import find
    except ImportError:
        return None
    try:
        parsed = SreOpParser().parse_sre(pattern, flags)
        found = find(parsed)
    except Exception:  # noqa: BLE001 - 파서가 못 읽는 패턴
        return None
    return any(item.starriness > 2 for item in found)


def empirical(pattern: str, flags: int, where: str = "search") -> dict:
    """실제 엔진에서 폭발하는가 — 자식 프로세스로 잰다."""
    parsed = ast.parse(pattern, flags)
    if not parsed.ok:
        return {"ok": False, "class": "parse-error", "witness": "", "peak_ms": 0.0}
    curve = witness.worst(parsed, where=where, timeout=CUTOFF)
    return {"ok": True, "class": curve.cls, "witness": curve.witness,
            "peak_ms": round(curve.peak * 1000, 2),
            "slope": round(curve.slope, 2),
            "runs": [(r.length, None if r.seconds is None else round(r.seconds * 1000, 2)) for r in curve.runs]}


def static_verdict(pattern: str, flags: int) -> dict:
    parsed = ast.parse(pattern, flags)
    if not parsed.ok:
        return {"ok": False, "kinds": [], "block": False}
    candidates = risk.candidates(parsed)
    return {"ok": True, "kinds": [c.kind for c in candidates],
            "block": any(c.severity == "block" for c in candidates)}


def run_labeled() -> dict:
    rows = labeled_patterns()
    log(f"라벨 코퍼스: {len(rows)}개 패턴 (regexploit tests)")
    table = []
    for pattern, flags, expected in rows:
        static = static_verdict(pattern, flags)
        emp = empirical(pattern, flags)
        other = regexploit_verdict(pattern, flags)
        table.append({"pattern": pattern, "flags": flags, "label": expected,
                      "static": static, "empirical": emp, "regexploit": other})
    # 정적 후보 vs 실제 폭발
    slow = ("timeout", "exponential", "quadratic")
    flagged = lambda r: bool(r["static"]["kinds"])  # noqa: E731
    tp = sum(1 for r in table if flagged(r) and r["empirical"]["class"] in slow)
    fp = sum(1 for r in table if flagged(r) and r["empirical"]["class"] not in slow)
    fn = sum(1 for r in table if not flagged(r) and r["empirical"]["class"] in slow)
    tn = sum(1 for r in table if not flagged(r) and r["empirical"]["class"] not in slow)
    agree = sum(1 for r in table if r["regexploit"] is not None
                and r["static"]["block"] == r["regexploit"])
    have_other = sum(1 for r in table if r["regexploit"] is not None)
    blows = [r for r in table if r["empirical"]["class"] in slow]
    log(f"  정적 후보: {sum(1 for r in table if flagged(r))} · 실제 느려짐: {len(blows)}")
    log(f"  후보 정밀도 {tp}/{tp + fp} · 후보 재현율 {tp}/{tp + fn} · 둘 다 아님 {tn}")
    log(f"  regexploit 대조 {agree}/{have_other}")
    return {"count": len(table), "tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "agree": agree, "have_other": have_other,
            "blow_count": len(blows), "rows": table}


# ── ② 공개 코드 코퍼스 ────────────────────────────────────────────────────
REPOS = {
    "django": "https://github.com/django/django.git",
    "requests": "https://github.com/psf/requests.git",
    "werkzeug": "https://github.com/pallets/werkzeug.git",
    "pip": "https://github.com/pypa/pip.git",
}
FUNCS = {"match", "fullmatch", "search", "sub", "findall", "split", "compile", "subn"}


def ensure_repos() -> dict[str, Path]:
    out = {}
    for name, url in REPOS.items():
        path = TMP / name
        if not path.exists():
            TMP.mkdir(parents=True, exist_ok=True)
            log(f"  내려받는 중: {name}")
            subprocess.run(["git", "clone", "--quiet", "--depth", "1", url, str(path)], check=False)
        if path.exists():
            out[name] = path
    return out


def code_patterns(path: Path) -> list[PatternUnit]:
    units: list[PatternUnit] = []
    for file in path.rglob("*.py"):
        if any(part in (".git", "node_modules", "tests", "test", "docs", "doc") for part in file.parts):
            continue
        try:
            tree = pyast.parse(file.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in pyast.walk(tree):
            if not isinstance(node, pyast.Call):
                continue
            func = node.func
            attr = func.attr if isinstance(func, pyast.Attribute) else (
                func.id if isinstance(func, pyast.Name) else "")
            if attr not in FUNCS or not node.args:
                continue
            first = node.args[0]
            if not (isinstance(first, pyast.Constant) and isinstance(first.value, str)):
                continue
            flags = 0
            for keyword in node.keywords:
                if keyword.arg == "flags":
                    flags = model._constant_flags(keyword.value)
            units.append(PatternUnit(name=f"{file.name}:{node.lineno}", pattern=first.value,
                                     flags=flags, where=attr, source=str(file.relative_to(path))))
    return units


def run_corpus() -> dict:
    repos = ensure_repos()
    all_units: list[PatternUnit] = []
    per_repo = {}
    for name, path in repos.items():
        units = code_patterns(path)
        per_repo[name] = len(units)
        all_units.extend(units)
        log(f"  {name}: {len(units)}개")
    log(f"공개 코드 정규식 {len(all_units)}개")

    flagged: list[dict] = []
    area_counter: Counter = Counter()
    severity_counter: Counter = Counter()
    t0 = time.perf_counter()
    for unit in all_units:
        parsed = ast.parse(unit.pattern, unit.flags)
        if not parsed.ok:
            continue
        candidates = risk.candidates(parsed)
        findings = rules.evaluate(parsed, unit, candidates, None)
        for finding in findings:
            area_counter[finding.area] += 1
            severity_counter[finding.severity] += 1
        if candidates:
            flagged.append({"name": unit.name, "pattern": unit.pattern,
                            "flags": unit.flag_letters(), "where": unit.where,
                            "source": unit.source, "kinds": [c.kind for c in candidates]})
    elapsed = time.perf_counter() - t0
    log(f"  판정 {elapsed:.1f}초 · 후보 있는 패턴 {len(flagged)}개")

    measured = []
    for row in flagged[:40]:
        emp = empirical(row["pattern"], 0)
        measured.append({**row, "empirical": emp})
        class_name = emp["class"]
        log(f"    {row['pattern'][:48]:<48} {','.join(row['kinds'])[:32]:<32} {class_name}")
    blows = [m for m in measured if m["empirical"]["class"] in ("timeout", "exponential", "quadratic")]
    return {"total": len(all_units), "per_repo": per_repo,
            "parse_fail": sum(1 for u in all_units if not ast.parse(u.pattern, u.flags).ok),
            "areas": dict(area_counter), "severity": dict(severity_counter),
            "seconds": round(elapsed, 2), "flagged": len(flagged),
            "measured": measured, "blows": len(blows),
            "flagged_rows": flagged}


# ── ③ 대조 ────────────────────────────────────────────────────────────────
def run_crosscheck(report: dict | None = None) -> dict:
    rows = labeled_patterns()
    agree = differ = unknown = 0
    details = []
    for pattern, flags, _expected in rows:
        ours = static_verdict(pattern, flags)
        theirs = regexploit_verdict(pattern, flags)
        if theirs is None or not ours["ok"]:
            unknown += 1
            continue
        if ours["block"] == theirs:
            agree += 1
        else:
            differ += 1
            details.append({"pattern": pattern, "ours": ours["block"], "regexploit": theirs,
                            "kinds": ours["kinds"]})
    log(f"regexploit 대조: 일치 {agree} · 불일치 {differ} · 판정 불가 {unknown}")
    for item in details[:10]:
        log(f"    {item['pattern'][:52]:<52} ours={item['ours']} theirs={item['regexploit']}")
    return {"agree": agree, "differ": differ, "unknown": unknown, "details": details}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("section", choices=["labeled", "corpus", "crosscheck", "all"], default="all",
                        nargs="?")
    args = parser.parse_args(argv)
    report: dict = {"generated": time.strftime("%Y-%m-%dT%H:%M:%S")}
    if args.section in ("labeled", "all"):
        report["labeled"] = run_labeled()
    if args.section in ("corpus", "all"):
        report["corpus"] = run_corpus()
    if args.section in ("crosscheck", "all"):
        report["crosscheck"] = run_crosscheck()
    out = CACHE / "measure-report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"저장: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
