"""패턴 묶음 불러오기 — 텍스트 · JSON · Python 소스.

정규식은 대개 코드 안에 흩어져 있다. 그래서 세 가지 모양을 읽는다.

    rules.txt      `name = /^\\d+$/i`  · `name: pattern`  ·  패턴 한 줄
    rules.json     {"patterns": [{"name","pattern","flags","where","note"}]}
    *.py           `re.fullmatch(r"...", x)` 같은 호출에서 패턴·플래그·용도를 뽑는다

`where` 는 이 패턴이 **무엇으로 쓰이는지**다: fullmatch / match / search / sub / findall / compile.
검증용(`fullmatch`)과 추출용(`search`)은 같은 패턴이라도 판정이 다르다.
"""

from __future__ import annotations

import ast as pyast
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

FLAG_BITS = {
    "i": re.IGNORECASE,
    "m": re.MULTILINE,
    "s": re.DOTALL,
    "x": re.VERBOSE,
    "a": re.ASCII,
}
FLAG_NAMES = {
    "IGNORECASE": re.IGNORECASE, "I": re.IGNORECASE,
    "MULTILINE": re.MULTILINE, "M": re.MULTILINE,
    "DOTALL": re.DOTALL, "S": re.DOTALL,
    "VERBOSE": re.VERBOSE, "X": re.VERBOSE,
    "ASCII": re.ASCII, "A": re.ASCII,
}
WHERE_NAMES = ("fullmatch", "match", "search", "sub", "findall", "split", "compile")


@dataclass
class PatternUnit:
    name: str
    pattern: str
    flags: int = 0
    where: str = "search"
    source: str = ""
    note: str = ""

    def flag_letters(self) -> str:
        out = ""
        for letter, bit in FLAG_BITS.items():
            if self.flags & bit:
                out += letter
        return out


@dataclass
class RuleSet:
    name: str
    units: list[PatternUnit] = field(default_factory=list)
    path: str = ""

    def __len__(self) -> int:
        return len(self.units)

    def get(self, name: str) -> PatternUnit | None:
        for unit in self.units:
            if unit.name == name:
                return unit
        return None


def _parse_slash(text: str) -> tuple[str, int]:
    """`/pattern/flags` 형태를 푼다."""
    if len(text) >= 2 and text.startswith("/"):
        end = text.rfind("/")
        if end > 0:
            body = text[1:end]
            letters = text[end + 1:].strip()
            flags = 0
            for letter in letters:
                if letter in FLAG_BITS:
                    flags |= FLAG_BITS[letter]
            return body, flags
    return text, 0


def _line_unit(line: str, where: str = "search") -> PatternUnit | None:
    text = line.rstrip("\n")
    if not text.strip() or text.lstrip().startswith(("#", "//")):
        return None
    name = ""
    body = text.strip()
    if " = " in body:
        name, body = body.split(" = ", 1)
    elif body.startswith("="):
        body = body[1:].strip()
    elif ": " in body and not body.startswith("("):
        head, rest = body.split(": ", 1)
        if " " not in head and len(head) < 40:
            name, body = head, rest
    pattern, flags = _parse_slash(body.strip())
    return PatternUnit(name=name.strip() or pattern[:24], pattern=pattern, flags=flags,
                       where=where)


def load_txt(path: Path) -> RuleSet:
    units: list[PatternUnit] = []
    where = "search"
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("@where "):
            candidate = stripped.split(None, 1)[1].strip()
            where = candidate if candidate in WHERE_NAMES else where
            continue
        unit = _line_unit(line, where=where)
        if unit is not None:
            unit.source = f"{path.name}:{number}"
            units.append(unit)
    return RuleSet(name=path.stem, units=units, path=str(path))


def load_json(path: Path) -> RuleSet:
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data.get("patterns", data) if isinstance(data, dict) else data
    units: list[PatternUnit] = []
    for row in rows:
        flags = 0
        raw_flags = row.get("flags", 0)
        if isinstance(raw_flags, int):
            flags = raw_flags
        else:
            for letter in str(raw_flags):
                flags |= FLAG_BITS.get(letter.lower(), 0)
        units.append(PatternUnit(
            name=row.get("name") or row.get("pattern", "")[:24],
            pattern=row.get("pattern", ""),
            flags=flags,
            where=row.get("where", "search"),
            source=f"{path.name}:{row.get('name', '?')}",
            note=row.get("note", ""),
        ))
    return RuleSet(name=data.get("name", path.stem) if isinstance(data, dict) else path.stem,
                   units=units, path=str(path))


def _constant_flags(node: pyast.AST) -> int:
    if isinstance(node, pyast.Constant) and isinstance(node.value, int):
        return node.value
    if isinstance(node, pyast.Attribute) and isinstance(node.value, pyast.Name) and node.value.id == "re":
        return FLAG_NAMES.get(node.attr, 0)
    if isinstance(node, pyast.BinOp) and isinstance(node.op, pyast.BitOr):
        return _constant_flags(node.left) | _constant_flags(node.right)
    return 0


def load_python(path: Path) -> RuleSet:
    tree = pyast.parse(path.read_text(encoding="utf-8", errors="replace"))
    functions: dict[int, str] = {}
    for node in pyast.walk(tree):
        if isinstance(node, (pyast.FunctionDef, pyast.AsyncFunctionDef)):
            for sub in pyast.walk(node):
                functions.setdefault(id(sub), node.name)
    units: list[PatternUnit] = []
    for node in pyast.walk(tree):
        if not isinstance(node, pyast.Call):
            continue
        func = node.func
        attr = func.attr if isinstance(func, pyast.Attribute) else (
            func.id if isinstance(func, pyast.Name) else "")
        if attr not in WHERE_NAMES:
            continue
        if not node.args:
            continue
        first = node.args[0]
        if not (isinstance(first, pyast.Constant) and isinstance(first.value, str)):
            continue
        flags = 0
        for keyword in node.keywords:
            if keyword.arg == "flags":
                flags = _constant_flags(keyword.value)
        if not flags:
            positional = {"compile": 1, "match": 1, "fullmatch": 1, "search": 1,
                          "findall": 1, "split": 1, "sub": 4, "subn": 4}
            index = positional.get(attr)
            if index is not None and len(node.args) > index:
                flags = _constant_flags(node.args[index])
        units.append(PatternUnit(
            name=f"{functions.get(id(node), '<module>')}#{node.lineno}",
            pattern=first.value,
            flags=flags,
            where=attr,
            source=f"{path.name}:{node.lineno}",
        ))
    return RuleSet(name=path.stem, units=units, path=str(path))


def load(path: str | Path) -> RuleSet:
    target = Path(path)
    if target.is_dir():
        units: list[PatternUnit] = []
        name = target.name
        for child in sorted(target.rglob("*")):
            if child.suffix.lower() in (".txt", ".json", ".py") and child.is_file():
                part = load(child)
                units.extend(part.units)
        return RuleSet(name=name, units=units, path=str(target))
    suffix = target.suffix.lower()
    if suffix == ".json":
        return load_json(target)
    if suffix == ".py":
        return load_python(target)
    return load_txt(target)
