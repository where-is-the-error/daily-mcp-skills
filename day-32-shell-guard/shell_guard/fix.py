"""고칠 수 있는 것만 고쳐 **새 파일**에 쓴다.

원본은 절대 덮어쓰지 않는다. 자동으로 고치는 것은 다섯 가지다 — 셔뱅, `set -euo
pipefail`, 인용 없는 확장, `read` 의 `-r`, `local x=$(…)` 의 분리, `mktemp` 뒤의
`trap`. 나머지는 사람이 판단해야 하므로 고치지 않고 목록으로만 남긴다.

고친 뒤 새 파일을 **다시 읽어** 규칙을 다시 적용한다. '고쳤다'는 말은 그때만 쓴다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .audit import Audit, audit
from .expand import predict
from .lexer import Expansion
from .parser import parse

AUTO_RULES = {
    "head-no-shebang", "head-bin-bash", "head-no-errexit", "head-no-nounset",
    "head-no-pipefail", "head-errexit-late", "quote-unquoted-var",
    "quote-unquoted-destructive", "quote-cd-unquoted", "quote-for-list",
    "flow-read-no-r", "flow-local-mask", "flow-local-toplevel", "clean-mktemp-no-trap",
}


@dataclass
class Change:
    line: int
    before: str
    after: str
    rule: str


@dataclass
class FixResult:
    source: str
    fixed: str
    changes: list[Change] = field(default_factory=list)
    manual: list[str] = field(default_factory=list)
    before: Audit | None = None
    after: Audit | None = None

    @property
    def auto_count(self) -> int:
        return len({c.rule for c in self.changes})


def _quote_expansions(raw: str, exps: list[Expansion]) -> str:
    """인용 밖 확장을 그 자리에서 큰따옴표로 감싼다 (`$D`/x → `"$D"`/x)."""
    out = raw
    offset = 0
    for exp in exps:
        if not exp.splittable:
            continue
        spot = out.find(exp.text, offset)
        if spot < 0:
            continue
        # 이미 따옴표 안이면 건드리지 않는다
        prefix = out[:spot]
        if prefix.count('"') % 2 == 1 or prefix.count("'") % 2 == 1:
            offset = spot + len(exp.text)
            continue
        out = out[:spot] + '"' + exp.text + '"' + out[spot + len(exp.text):]
        offset = spot + len(exp.text) + 2
    return out


def _ends_with_continuation(line: str) -> bool:
    return line.rstrip().endswith("\\")


def fix(source: str, path: str = "", values: dict[str, str] | None = None) -> FixResult:
    before = audit(source, path, values)
    lines = source.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    result = FixResult(source=source, fixed="", before=before)
    changes: list[Change] = []

    shebang = lines[0] if lines and lines[0].startswith("#!") else ""
    if not shebang:
        lines.insert(0, "#!/usr/bin/env bash")
        changes.append(Change(1, "(없음)", "#!/usr/bin/env bash", "head-no-shebang"))
        shebang_index = 0
    else:
        shebang_index = 0
        if before.has("head-bin-bash"):
            old = lines[0]
            lines[0] = "#!/usr/bin/env bash"
            changes.append(Change(1, old, lines[0], "head-bin-bash"))

    if not before.script.has_set("errexit") or before.has("head-no-nounset") or \
            before.has("head-no-pipefail"):
        flags = ["-e", "-u"]
        if not before.script.is_posix_shell:
            flags.append("pipefail")
        wanted = " ".join(flags)
        command = "set -euo pipefail" if "pipefail" in flags else "set -eu"
        insert_at = shebang_index + 1
        # 이미 set 줄이 있으면 그 줄을 고친다
        replaced = False
        for index, line in enumerate(lines):
            if re.fullmatch(r"\s*set\s+[-+][a-zA-Z]+\s*(pipefail)?\s*", line):
                if before.has("head-errexit-late") or "e" not in line:
                    old = lines[index]
                    lines[index] = command
                    changes.append(Change(index + 1, old, command, "head-no-errexit"))
                    replaced = True
                    insert_at = index + 1
                break
        if not replaced:
            lines.insert(insert_at, command)
            changes.append(Change(insert_at + 1, "(없음)", command,
                                  "head-no-errexit" if before.has("head-no-errexit")
                                  else "head-no-pipefail"))

    offset = len(lines) - len(source.split("\n")) + (1 if source.endswith("\n") else 0)
    script = parse("\n".join(lines), path)

    by_line: dict[int, list[tuple[int, int, str]]] = {}
    read_lines: dict[int, str] = {}
    local_lines: dict[int, str] = {}
    for seg in script.segments:
        command, args = seg.effective()
        if command == "read" and "-r" not in seg.arg_texts and \
                "--raw" not in seg.arg_texts:
            read_lines[seg.line] = seg.raw
        if command in ("local", "declare", "typeset") and args and \
                args[0].raw.startswith(tuple("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_")) and \
                "=" in args[0].raw and any(e.kind in ("cmdsub", "backtick")
                                           for e in args[0].exps):
            local_lines[seg.line] = seg.raw
        if seg.keyword in ("for", "case"):
            continue
        for position, word in enumerate(seg.argv):
            if not word.exps:
                continue
            if word.raw.startswith("'") or word.raw.startswith('"') is False and False:
                continue
            targets = [e for e in word.exps if e.splittable]
            if not targets:
                continue
            if position == 0 and word.raw.startswith("-"):
                continue
            if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", word.raw):
                continue
            new_raw = _quote_expansions(word.raw, targets)
            if new_raw != word.raw:
                start = word.col
                by_line.setdefault(word.line, []).append(
                    (start, start + len(word.raw), new_raw))

    for number in sorted(by_line, reverse=True):
        line = lines[number - 1]
        replacements = sorted(by_line[number], reverse=True)
        changed = line
        for start, end, new_raw in replacements:
            if changed[start:end] != line[start:end]:
                # 앞선 삽입이 오프셋을 밀었다 — 이 줄은 건너뛴다
                continue
            changed = changed[:start] + new_raw + changed[end:]
        if changed != line:
            lines[number - 1] = changed
            changes.append(Change(number, line, changed, "quote-unquoted-var"))

    for number in sorted(read_lines):
        line = lines[number - 1]
        if re.search(r"\bread\b(?!\s+-[a-zA-Z]*r)", line):
            new_line = re.sub(r"(\bread)\b(?!\s+-[a-zA-Z]*r)", r"\1 -r", line, count=1)
            if new_line != line:
                lines[number - 1] = new_line
                changes.append(Change(number, line, new_line, "flow-read-no-r"))

    # 함수 밖 `local` 은 오류다 — 키워드만 지운다
    top_local = [seg for seg in script.segments
                 if seg.effective()[0] == "local" and not seg.in_function]
    for seg in sorted(top_local, key=lambda s: s.line, reverse=True):
        line = lines[seg.line - 1]
        new_line = re.sub(r"^(\s*)local\s+", r"\1", line, count=1)
        if new_line != line:
            lines[seg.line - 1] = new_line
            changes.append(Change(seg.line, line, new_line, "flow-local-toplevel"))

    for number in sorted(local_lines, reverse=True):
        line = lines[number - 1]
        match = re.match(r"^(\s*)(local|declare|typeset)\s+([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line)
        if not match:
            continue
        indent, keyword, name, value = match.groups()
        if not value.strip().endswith(")") and "$(" not in value:
            continue
        replacement = [f"{indent}{keyword} {name}", f"{indent}{name}={value}"]
        lines[number - 1:number] = replacement
        changes.append(Change(number, line, "\n".join(replacement), "flow-local-mask"))

    # mktemp 뒤에 trap — 변수 이름을 찾아 건다
    script = parse("\n".join(lines), path)
    tmp_var = None
    tmp_line = None
    for seg in script.segments:
        for name, word in seg.assigns:
            if any("mktemp" in e.inner for e in word.exps
                   if e.kind in ("cmdsub", "backtick")):
                tmp_var, tmp_line = name, seg.line
                break
        if tmp_var:
            break
        if seg.command == "mktemp":
            tmp_line = seg.line
            break
    if tmp_var and tmp_line and not any(s.command == "trap" for s in script.segments):
        indent = ""
        if tmp_line <= len(lines):
            match = re.match(r"^(\s*)", lines[tmp_line - 1])
            indent = match.group(1) if match else ""
        trap_line = f"{indent}trap 'rm -rf -- \"${tmp_var}\"' EXIT"
        lines.insert(tmp_line, trap_line)
        changes.append(Change(tmp_line + 1, "(없음)", trap_line, "clean-mktemp-no-trap"))

    fixed = "\n".join(lines) + ("\n" if source.endswith("\n") or not source.endswith("\n") else "")
    if not fixed.endswith("\n"):
        fixed += "\n"
    result.fixed = fixed
    result.changes = sorted(changes, key=lambda c: c.line)
    result.after = audit(fixed, path, values)
    # '사람이 판단할 것' = 고친 뒤에도 남아 있는 규칙 중 자동으로 못 고치는 것
    result.manual = [rule for rule in result.after.rules_hit if rule not in AUTO_RULES]
    return result


def _manual_rules(before: Audit) -> set[str]:
    return {rule for rule in before.rules_hit if rule not in AUTO_RULES}


@dataclass
class Comparison:
    before: Audit
    after: Audit
    resolved: list[str] = field(default_factory=list)
    remaining: list[str] = field(default_factory=list)
    introduced: list[str] = field(default_factory=list)
    lost_lines: list[str] = field(default_factory=list)

    @property
    def score_delta(self) -> int:
        return self.after.score - self.before.score


def compare(before: Audit, after: Audit, before_src: str = "", after_src: str = "",
            rewritten: list[str] | None = None) -> Comparison:
    result = Comparison(before, after)
    result.resolved = [r for r in before.rules_hit if r not in after.rules_hit]
    result.remaining = [r for r in before.rules_hit if r in after.rules_hit]
    result.introduced = [r for r in after.rules_hit if r not in before.rules_hit]
    if before_src and after_src:
        after_lines = {line.strip() for line in after_src.splitlines()}
        touched = {line.strip() for line in (rewritten or [])}
        result.lost_lines = [line for line in before_src.splitlines()
                             if line.strip() and line.strip() not in after_lines
                             and line.strip() not in touched
                             and not line.strip().startswith("#")]
    return result


def write_fixed(fix_result: FixResult, output: str, original: str = "") -> Path:
    target = Path(output).expanduser().resolve()
    if original:
        source_path = Path(original).expanduser().resolve()
        if target == source_path:
            raise ValueError("원본을 덮어쓰지 않습니다 — 다른 이름을 주세요")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(fix_result.fixed, encoding="utf-8")
    target.chmod(0o755)
    return target


def argv_preview(audit_result: Audit, values: dict[str, str] | None = None) -> list[tuple[int, list[str]]]:
    out = []
    for seg in audit_result.script.segments:
        if seg.is_control or not seg.argv:
            continue
        fields, _unknown = [], []
        for word in seg.argv:
            prediction = predict(word, values or {})
            fields.extend(prediction.fields)
        out.append((seg.line, fields))
    return out
