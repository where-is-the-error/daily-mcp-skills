#!/usr/bin/env python3
"""shellcheck 와 **같은 파일, 같은 줄**에서 대조한다.

    python3 tools/shellcheck_crosscheck.py
    python3 tools/shellcheck_crosscheck.py --dir work/corpus --out work/crosscheck.json

shellcheck(GPL-3.0)는 저장소에 넣지 않고 **도구로만** 부른다.

두 가지를 따로 센다.

- **동등 쌍** — 같은 것을 재는 규칙과 SC 코드. 여기서 어긋나면 이 도구가 틀린 것이다
  (예: `read` 에 `-r` 이 없음 ↔ SC2162).
- **넓은 짝** — 내 규칙이 더 좁은 경우(예: 인용 없는 확장 ↔ SC2086). 이때는
  정밀도(내 지적 중 shellcheck 도 지적)와 재현율(shellcheck 지적 중 내가 지적)을
  따로 적는다. 하나로 평균 내면 뜻이 사라진다.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from shell_guard.audit import audit  # noqa: E402

EQUIVALENT: dict[str, set[int]] = {
    "flow-read-no-r": {2162},
    "quote-printf-format": {2059},
    "flow-local-mask": {2155},
    "clean-trap-quoting": {2064},
    "port-function-keyword-sh": {2112},
    "port-double-bracket-sh": {3010},
}

BROAD: dict[str, tuple[set[str], set[int]]] = {
    "인용 — 쪼개질 수 있는 확장": (
        {"quote-unquoted-var", "quote-unquoted-destructive", "quote-test-unquoted",
         "quote-cd-unquoted", "quote-for-list", "quote-cmdsub-unquoted",
         "quote-word-count"},
        {2086, 2046},
    ),

}


@dataclass
class Stats:
    both: int = 0
    mine_only: int = 0
    sc_only: int = 0
    examples: list[str] = field(default_factory=list)

    @property
    def union(self) -> int:
        return self.both + self.mine_only + self.sc_only

    @property
    def agreement(self) -> float:
        return 100.0 * self.both / self.union if self.union else float("nan")

    @property
    def precision(self) -> float:
        mine = self.both + self.mine_only
        return 100.0 * self.both / mine if mine else float("nan")

    @property
    def recall(self) -> float:
        theirs = self.both + self.sc_only
        return 100.0 * self.both / theirs if theirs else float("nan")

    def row(self, name: str) -> dict:
        return {"name": name, "both": self.both, "mine_only": self.mine_only,
                "sc_only": self.sc_only,
                "agreement": round(self.agreement, 1) if self.union else None,
                "precision": round(self.precision, 1) if self.both + self.mine_only else None,
                "recall": round(self.recall, 1) if self.both + self.sc_only else None,
                "examples": self.examples[:3]}


def find_shellcheck() -> str:
    for candidate in ("shellcheck", str(Path.home() / ".local" / "bin" / "shellcheck")):
        found = shutil.which(candidate) if "/" not in candidate else candidate
        if found and Path(found).exists():
            return found
    raise SystemExit("shellcheck 를 찾을 수 없습니다 — pip install shellcheck-py")


def run_shellcheck(binary: str, text: str) -> list[dict]:
    first = text.split("\n", 1)[0]
    dialect = "sh" if first.strip() in ("#!/bin/sh", "#!/bin/sh -e", "#!/bin/dash") else "bash"
    result = subprocess.run([binary, "-f", "json", "-s", dialect, "-"],
                            input=text, capture_output=True, text=True, timeout=60)
    try:
        return json.loads(result.stdout or "[]")
    except json.JSONDecodeError:
        return []


def bash_parses(text: str) -> bool:
    result = subprocess.run(["bash", "-n", "-"], input=text, capture_output=True,
                            text=True, timeout=30)
    return result.returncode == 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", default=str(ROOT / "work" / "corpus"))
    parser.add_argument("--out", default=str(ROOT / "work" / "crosscheck.json"))
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args(argv)

    binary = find_shellcheck()
    files = sorted([*Path(args.dir).glob("*.sh"), *Path(args.dir).glob("*.bash")])
    if args.limit:
        files = files[:args.limit]
    equivalent = {rule: Stats() for rule in EQUIVALENT}
    broad = {name: Stats() for name in BROAD}
    sc_total = 0
    my_total = 0
    scanned = 0
    my_parse_errors = 0
    bash_failures = 0
    both_parse_failures = 0
    sc_codes: dict[int, int] = defaultdict(int)

    for path in files:
        text = path.read_text(encoding="utf-8", errors="replace")
        result = audit(text, str(path))
        sc = run_shellcheck(binary, text)
        scanned += 1
        sc_total += len(sc)
        my_total += len(result.findings)
        if result.script.errors:
            my_parse_errors += 1
        bash_ok = bash_parses(text)
        if not bash_ok:
            bash_failures += 1
            if result.script.errors:
                both_parse_failures += 1

        sc_lines: dict[int, set[int]] = defaultdict(set)
        for item in sc:
            sc_lines[int(item["line"])].add(int(item["code"]))
            sc_codes[int(item["code"])] += 1
        my_lines: dict[int, set[str]] = defaultdict(set)
        for finding in result.findings:
            my_lines[finding.line].add(finding.rule)

        def tally(target: Stats, rules: set[str], codes: set[int]) -> None:
            mine = {line for line, found in my_lines.items() if found & rules}
            theirs = {line for line, found in sc_lines.items() if found & codes}
            target.both += len(mine & theirs)
            target.mine_only += len(mine - theirs)
            target.sc_only += len(theirs - mine)
            for line in sorted(mine - theirs)[:1]:
                if len(target.examples) < 3:
                    target.examples.append(f"{path.name}:{line}")

        for rule, codes in EQUIVALENT.items():
            tally(equivalent[rule], {rule}, codes)
        for name, (rules, codes) in BROAD.items():
            tally(broad[name], rules, codes)

    rows_equivalent = [stats.row(rule) for rule, stats in equivalent.items()
                       if stats.union]
    rows_broad = [stats.row(name) for name, stats in broad.items() if stats.union]
    eq_both = sum(row["both"] for row in rows_equivalent)
    eq_union = sum(row["both"] + row["mine_only"] + row["sc_only"] for row in rows_equivalent)
    report = {
        "scanned": scanned,
        "shellcheck_version": subprocess.run([binary, "--version"], capture_output=True,
                                              text=True).stdout.splitlines()[1].strip(),
        "my_findings": my_total,
        "sc_findings": sc_total,
        "equivalent": rows_equivalent,
        "equivalent_agreement": round(100.0 * eq_both / eq_union, 1) if eq_union else None,
        "equivalent_both": eq_both,
        "equivalent_union": eq_union,
        "broad": rows_broad,
        "parse": {"my_errors": my_parse_errors, "bash_failures": bash_failures,
                  "both": both_parse_failures},
        "top_sc_codes": sorted(sc_codes.items(), key=lambda pair: -pair[1])[:12],
    }
    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"검사 {scanned}개 · shellcheck {report['shellcheck_version']} · "
          f"내 판정 {my_total} · shellcheck {sc_total}")
    print(f"동등 쌍 일치 {report['equivalent_agreement']}% "
          f"({eq_both}/{eq_union})")
    for row in rows_equivalent:
        print(f"  {row['name']:28} both {row['both']:3} · 나만 {row['mine_only']:3} · "
              f"SC만 {row['sc_only']:3}")
    for row in rows_broad:
        print(f"  [넓은] {row['name']:24} 정밀도 {row['precision']}% · 재현율 {row['recall']}%")
    print(f"파싱: 내 오류 {my_parse_errors} · bash -n 실패 {bash_failures} · 둘 다 {both_parse_failures}")
    print(target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
