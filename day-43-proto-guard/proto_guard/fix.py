"""fix — 뜻이 보존되는 자동 수정만 새 폴더에 쓰고, 다시 읽어 채점한다."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from .audit import AuditResult, audit_bundle
from .bundle import Bundle, load_bundle_dir
from .finding import Finding
from .lint import upper_snake
from .rule_defs import RULES

AUTO_RULES = {
    "import-unused",
    "oneof-empty",
    "enum-zero-missing",
    "enum-value-number-duplicate",
    "diff-field-removed-unreserved",
    "diff-field-removed-name-not-reserved",
    "diff-enum-value-removed-unreserved",
}

AUTO_DESCRIPTIONS = {
    "import-unused": "쓰지 않는 import 줄 삭제",
    "oneof-empty": "빈 oneof 블록 삭제",
    "enum-zero-missing": "proto3 enum 맨 앞에 <ENUM>_UNSPECIFIED = 0 추가",
    "enum-value-number-duplicate": "enum 에 option allow_alias = true; 추가",
    "diff-field-removed-unreserved": "지운 필드의 번호와 이름을 reserved 로 추가",
    "diff-field-removed-name-not-reserved": "지운 필드의 이름을 reserved 로 추가",
    "diff-enum-value-removed-unreserved": "지운 enum 값의 번호와 이름을 reserved 로 추가",
}


@dataclass
class FixItem:
    rule: str
    file: str
    line: int
    symbol: str
    description: str
    auto: bool

    def to_dict(self) -> dict:
        return {"rule": self.rule, "file": self.file, "line": self.line, "symbol": self.symbol,
                "description": self.description, "auto": self.auto}


def _enum_of_symbol(bundle: Bundle, symbol: str):
    """symbol = '<enum fq>.<value>' 또는 '<enum fq>'."""
    model = bundle.model
    if symbol in model.enums:
        return model.enums[symbol]
    if "." in symbol:
        en = model.enums.get(symbol.rsplit(".", 1)[0])
        if en is not None:
            return en
    return None


def plan_fixes(bundle: Bundle, result: AuditResult) -> list[FixItem]:
    model = bundle.model
    items: list[FixItem] = []
    for f in result.findings:
        rule = RULES.get(f.rule)
        if rule is None:
            continue
        auto = bool(rule.fixable and f.rule in AUTO_RULES)
        description = AUTO_DESCRIPTIONS.get(f.rule, "사람이 판단해 고칩니다")
        if auto:
            # 실제로 적용 가능한지 확인
            if f.rule == "enum-zero-missing":
                en = _enum_of_symbol(bundle, f.symbol)
                if en is None or en.value_by_name(upper_snake(en.name) + "_UNSPECIFIED") is not None:
                    auto, description = False, "추가할 0 값 이름이 이미 있어 사람이 정합니다"
            elif f.rule == "enum-value-number-duplicate":
                en = _enum_of_symbol(bundle, f.symbol)
                if en is None or en.allow_alias:
                    auto = False
            elif f.rule == "oneof-empty":
                msg_fq, _, oneof_name = f.symbol.rpartition(".")
                msg = model.messages.get(msg_fq)
                if msg is None or not any(o.name == oneof_name for o in msg.oneofs):
                    auto = False
            elif f.rule in ("diff-field-removed-unreserved", "diff-field-removed-name-not-reserved"):
                msg_fq, _, old_name = f.symbol.rpartition(".")
                msg = model.messages.get(msg_fq)
                old_msg = bundle.baseline_model.messages.get(msg_fq)
                if msg is None or old_msg is None or old_msg.field_by_name(old_name) is None:
                    auto = False
            elif f.rule == "diff-enum-value-removed-unreserved":
                en_fq, _, old_name = f.symbol.rpartition(".")
                en = model.enums.get(en_fq)
                old_en = bundle.baseline_model.enums.get(en_fq)
                if en is None or old_en is None or old_en.value_by_name(old_name) is None:
                    auto = False
        items.append(FixItem(rule=f.rule, file=f.file, line=f.line, symbol=f.symbol,
                             description=description, auto=auto))
    return items


def _indent_of(lines: list[str], line: int, fallback: str = "  ") -> str:
    if 1 <= line <= len(lines):
        text = lines[line - 1]
        stripped = text.lstrip(" \t")
        if stripped and not stripped.startswith(("}", ")")):
            return text[: len(text) - len(stripped)]
    return fallback


def _blank_edit() -> dict:
    return {"inserts_before": {}, "inserts_after": {}, "deletes": []}


def _collect_edits(bundle: Bundle, files_lines: dict[str, list[str]],
                   items: list[FixItem]) -> dict[str, dict]:
    model = bundle.model
    edits: dict[str, dict] = {}

    def edit_for(file_key: str) -> dict:
        return edits.setdefault(file_key, _blank_edit())

    def add_before(file_key: str, line: int, text: str) -> None:
        edit_for(file_key)["inserts_before"].setdefault(line, []).append(text)

    def add_after(file_key: str, line: int, text: str) -> None:
        edit_for(file_key)["inserts_after"].setdefault(line, []).append(text)

    for item in items:
        if not item.auto:
            continue
        fk = item.file
        lines = files_lines.get(fk)
        if lines is None:
            continue
        if item.rule == "import-unused":
            info = model.files.get(fk)
            if info is None:
                continue
            node = next((i for i in info.imports if i.path == item.symbol), None)
            if node is not None:
                edit_for(fk)["deletes"].append((node.line, node.end_line))
        elif item.rule == "oneof-empty":
            msg_fq, _, oneof_name = item.symbol.rpartition(".")
            msg = model.messages.get(msg_fq)
            if msg is None:
                continue
            oneof = next((o for o in msg.oneofs if o.name == oneof_name), None)
            if oneof is not None:
                edit_for(fk)["deletes"].append((oneof.line, oneof.end_line))
        elif item.rule == "enum-zero-missing":
            en = _enum_of_symbol(bundle, item.symbol)
            if en is None or not en.values:
                continue
            candidate = upper_snake(en.name) + "_UNSPECIFIED"
            first_line = en.values[0].line
            indent = _indent_of(lines, first_line)
            add_before(fk, first_line, f"{indent}{candidate} = 0;")
        elif item.rule == "enum-value-number-duplicate":
            en = _enum_of_symbol(bundle, item.symbol)
            if en is None or not en.values:
                continue
            indent = _indent_of(lines, en.values[0].line)
            add_after(fk, en.line, f"{indent}option allow_alias = true;")
        elif item.rule in ("diff-field-removed-unreserved", "diff-field-removed-name-not-reserved"):
            msg_fq, _, old_name = item.symbol.rpartition(".")
            msg = model.messages.get(msg_fq)
            old_msg = bundle.baseline_model.messages.get(msg_fq)
            if msg is None or old_msg is None:
                continue
            old_fld = old_msg.field_by_name(old_name)
            if old_fld is None:
                continue
            base_indent = _indent_of(lines, msg.line) + "  "
            indent = _indent_of(lines, msg.fields[0].line, base_indent) if msg.fields else base_indent
            if item.rule == "diff-field-removed-unreserved" and not msg.reserved_contains(old_fld.number):
                add_before(fk, msg.end_line, f"{indent}reserved {old_fld.number};")
            if old_fld.name not in msg.reserved_names:
                add_before(fk, msg.end_line, f'{indent}reserved "{old_fld.name}";')
        elif item.rule == "diff-enum-value-removed-unreserved":
            en_fq, _, old_name = item.symbol.rpartition(".")
            en = model.enums.get(en_fq)
            old_en = bundle.baseline_model.enums.get(en_fq)
            if en is None or old_en is None:
                continue
            old_val = old_en.value_by_name(old_name)
            if old_val is None:
                continue
            base_indent = _indent_of(lines, en.line) + "  "
            indent = _indent_of(lines, en.values[0].line, base_indent) if en.values else base_indent
            if not en.reserved_contains(old_val.number):
                add_before(fk, en.end_line, f"{indent}reserved {old_val.number};")
            if old_val.name not in en.reserved_names:
                add_before(fk, en.end_line, f'{indent}reserved "{old_val.name}";')
    return {k: v for k, v in edits.items() if v["deletes"] or v["inserts_before"] or v["inserts_after"]}


def _apply_edits(lines: list[str], edit: dict) -> list[str]:
    deletes = {d[0]: d[1] for d in edit["deletes"]}
    out: list[str] = []
    i = 1
    n = len(lines)
    while i <= n:
        for text in edit["inserts_before"].get(i, []):
            out.append(text + "\n")
        if i in deletes:
            end = deletes[i]
            # 삭제 구간 안의 after-insert 는 버린다
            i = end + 1
            continue
        out.append(lines[i - 1])
        for text in edit["inserts_after"].get(i, []):
            out.append(text + "\n")
        i += 1
    return out


def _read_lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines(keepends=True)


def write_fixed(src: str | Path, out: str | Path) -> dict:
    src_p = Path(src).expanduser().resolve()
    out_p = Path(out).expanduser().resolve()
    if not src_p.is_dir():
        raise FileNotFoundError(f"폴더가 아닙니다: {src_p}")
    if out_p == src_p:
        raise ValueError("출력 폴더가 원본과 같습니다 — 원본 덮어쓰기 거부")
    if src_p in out_p.parents or out_p in src_p.parents:
        raise ValueError("출력 폴더가 원본 안이거나 원본의 부모입니다 — 거부")
    if out_p.exists() and any(out_p.iterdir()):
        raise FileExistsError(f"출력 폴더가 비어 있지 않습니다: {out_p}")
    bundle = load_bundle_dir(src_p)
    before = audit_bundle(bundle)
    items = plan_fixes(bundle, before)
    files_lines = {key: text.splitlines(keepends=True) for key, text in bundle.sources.items()}
    edits = _collect_edits(bundle, files_lines, items)
    shutil.copytree(src_p, out_p, dirs_exist_ok=True)
    for rel, edit in edits.items():
        target = out_p / rel
        new_lines = _apply_edits(files_lines[rel], edit)
        target.write_text("".join(new_lines), encoding="utf-8")
    after_bundle = load_bundle_dir(out_p)
    after = audit_bundle(after_bundle)
    applied = [it for it in items if it.auto and it.file in edits] + \
              [it for it in items if it.auto and it.rule not in AUTO_RULES]
    return {
        "before": before,
        "after": after,
        "items": items,
        "applied": [it for it in items if it.auto],
        "out": str(out_p),
        "files_changed": sorted(edits),
        "comparison": compare_audits(before, after),
    }


def compare_audits(before: AuditResult, after: AuditResult) -> dict:
    before_rules = {f.rule for f in before.findings}
    after_rules = {f.rule for f in after.findings}
    resolved_rules = sorted(before_rules - after_rules)
    added_rules = sorted(after_rules - before_rules)
    new_rules = [r for r in added_rules if RULES[r].severity in ("block", "warn", "hold")]
    new_notes = [r for r in added_rules if RULES[r].severity == "note"]
    resolved_findings = sum(1 for f in before.findings if f.rule in resolved_rules)
    return {
        "score": [before.score, after.score],
        "verdict": [before.verdict, after.verdict],
        "counts": [dict(before.counts), dict(after.counts)],
        "resolved_rules": resolved_rules,
        "resolved_rule_count": len(resolved_rules),
        "resolved_finding_count": resolved_findings,
        "new_rules": new_rules,
        "new_notes": new_notes,
        "before_rules_hit": before.rules_hit,
        "after_rules_hit": after.rules_hit,
    }
