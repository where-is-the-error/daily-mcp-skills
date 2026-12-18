#!/usr/bin/env python3
"""필드 나누기 모델을 **진짜 bash** 와 대조한다.

    python3 tools/bash_crosscheck.py --cases 240

값은 이 스크립트가 정한 상수만 쓴다(검사 대상 스크립트는 실행하지 않는다).
bash 는 `set -f` 로 글롭을 끄고 `set -- <단어>` 로 인자를 만든 뒤 개수와 내용을
출력한다. 이 모델이 POSIX 를 잘못 구현했다면 여기서 어긋난다.
"""

from __future__ import annotations

import argparse
import itertools
import json
import random
import shlex
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from shell_guard.expand import predict  # noqa: E402
from shell_guard.lexer import tokenize, words_only  # noqa: E402

TEMPLATES = [
    "$X",
    '"$X"',
    "a$X",
    "$X-a",
    "$X$Y",
    "${X:-d}",
    "${X:-a b}",
    '"${X:-a b}"',
    "${X:+set}",
    "p${X}s",
    '"p${X}s"',
    "$1",
    "$X/",
    '"$X"/',
    "${#X}",
    "a${X}b",
    '"$X"$Y',
    'a"$X"b',
    '"$1"',
    "${X:-$Y}",
]

VALUES = ["", "a", "a b", " a ", "a\tb", "a  b", "x y z", "*", "a*b"]


def bash_fields(word: str, values: dict[str, str]) -> list[str]:
    prelude = ["set -f"]
    for name, value in values.items():
        if name.isdigit():
            continue
        prelude.append(f"{name}={shlex.quote(value)}")
    if "1" in values:
        prelude.append("set -- " + shlex.quote(values["1"]))
    program = "\n".join(prelude + [
        "set -- " + word,
        'printf "%s\\n" "$#"',
        'for a in "$@"; do printf "[%s]\\n" "$a"; done',
    ])
    result = subprocess.run(["bash", "-c", program], capture_output=True, text=True,
                            timeout=30)
    if result.returncode != 0:
        return []
    lines = result.stdout.splitlines()
    return [line[1:-1] for line in lines[1:]]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=int, default=240)
    parser.add_argument("--out", default=str(ROOT / "work" / "bash-crosscheck.json"))
    args = parser.parse_args(argv)

    rnd = random.Random(32)
    combos: list[tuple[str, dict[str, str]]] = []
    for template in TEMPLATES:
        if "$Y" in template:
            for first, second in itertools.product(VALUES, repeat=2):
                combos.append((template, {"X": first, "Y": second}))
        elif "$1" in template:
            for value in VALUES:
                combos.append((template, {"1": value}))
        else:
            for value in VALUES:
                combos.append((template, {"X": value}))
    rnd.shuffle(combos)
    combos = combos[:args.cases]

    agree = 0
    skipped = 0
    mismatches = []
    for word, values in combos:
        expected = bash_fields(word, values)
        parsed = words_only(tokenize(word))
        if len(parsed) != 1:
            mismatches.append({"word": word, "values": values, "error": "lexer"})
            continue
        prediction = predict(parsed[0], values)
        if prediction.unknown:
            skipped += 1
            continue
        if prediction.fields == expected:
            agree += 1
        else:
            mismatches.append({"word": word, "values": values,
                               "mine": prediction.fields, "bash": expected})

    comparable = len(combos) - skipped
    report = {"cases": len(combos), "comparable": comparable, "agree": agree,
              "skipped": skipped,
              "rate": round(100.0 * agree / comparable, 1) if comparable else None,
              "mismatches": mismatches[:20]}
    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"대조 {len(combos)}건 · 비교 {comparable}건 · 일치 {agree}건 · "
          f"{report['rate']}% · 모른다 {skipped}건")
    for item in mismatches[:6]:
        print("  어긋남:", item)
    print(target)
    return 0 if agree == comparable else 1


if __name__ == "__main__":
    raise SystemExit(main())
