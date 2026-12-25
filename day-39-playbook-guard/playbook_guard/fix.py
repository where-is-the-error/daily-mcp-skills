"""고치기 — 자동으로 안전하게 고칠 수 있는 것만 새 파일에 쓰고, 다시 읽어 채점한다.

원본은 건드리지 않는다(이미 있는 파일 덮어쓰기 거부). 줄 번호·열 위치는 YAML 노드에서 오므로
주석·줄바꿈·들여쓰기를 그대로 둔 채 토큰만 바꾸거나 줄을 끼워 넣는다.
흐름 스타일(`{...}`)·자유 형식 모듈 인자처럼 안전하게 못 고치는 것은 사람 몫으로 남긴다.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import audit as audit_mod
from . import catalog as C
from . import model as M
from . import yaml11 as Y

ALLOWED_SUFFIXES = (".yml", ".yaml")

# 이 규칙들은 자동으로 고칠 수 있다(조건을 만족할 때만).
AUTO_RULES = frozenset({
    "module-unqualified", "yaml11-mode-octal-int", "yaml11-mode-bare-int",
    "module-state-latest", "module-tls-verify-off", "module-get-url-http",
    "module-shell-where-command", "secret-no-log-missing",
    "module-template-no-validate", "module-copy-no-validate", "module-lineinfile-sudoers-validate",
})


@dataclass
class Edit:
    line: int            # 0-based
    col: int             # 0-based
    old: str
    new: str


@dataclass
class Insert:
    after_line: int      # 0-based — 이 줄 다음에 넣는다
    text: str


def _pairs_by_name(node: Y.Node) -> dict[str, tuple[Y.Node, Y.Node]]:
    return {name: (key_node, value_node) for name, key_node, value_node in node.pairs}


def _token_text(node: Y.Node, new_value: str) -> str:
    if node.style == "'":
        return "'" + new_value.replace("'", "''") + "'"
    if node.style == '"':
        return '"' + new_value.replace('"', '\\"') + '"'
    return new_value


def harden_plan(project: M.Project, result: audit_mod.AuditResult) -> dict:
    auto: list[dict] = []
    human: list[dict] = []
    for f in result.by_severity():
        item = {"rule": f.rule, "detail": f.detail, "file": f.file, "line": f.line,
                "severity": f.severity}
        if f.rule in AUTO_RULES and f.file and _task_at(project, f.file, f.line) is not None:
            auto.append(item)
        else:
            human.append(item)
    order = {r: i for i, r in enumerate(["module-unqualified", "yaml11-mode-octal-int",
                                          "yaml11-mode-bare-int", "module-state-latest",
                                          "module-get-active", "module-tls-verify-off",
                                          "module-get-url-http", "module-shell-where-command",
                                          "module-template-no-validate", "module-copy-no-validate",
                                          "module-lineinfile-sudoers-validate", "secret-no-log-missing"])}
    auto.sort(key=lambda it: (order.get(it["rule"], 99), it["file"] or "", it["line"] or 0))
    return {"auto": auto, "human": human}


def _task_at(project: M.Project, file_rel: str, line: int | None) -> M.Task | None:
    if line is None:
        return None
    for task in project.all_tasks() + project.all_handlers():
        if task.file == file_rel and task.line == line:
            return task
    return None


def _last_line(node: Y.Node) -> int:
    """노드가 실제로 차지한 마지막 줄 (1-based). PyYAML end_mark 는 다음 토큰을 가리켜 줄 수가 다르다."""
    if node.kind == "scalar":
        if node.style in ("|", ">"):
            return max(node.line, node.end_line - 1)
        return node.line
    if node.kind == "seq":
        return max((_last_line(item) for item in node.items), default=node.line)
    return max((max(_last_line(k), _last_line(v)) for _, k, v in node.pairs), default=node.line)


def apply_auto_fixes(project: M.Project, source_rel: str) -> dict:
    """원본 텍스트에 자동 수정을 적용한 새 텍스트와 적용 목록을 낸다."""
    lf = project.by_rel.get(source_rel)
    if lf is None:
        raise FileNotFoundError(source_rel)
    if lf.kind not in (M.KIND_PLAYBOOK, M.KIND_TASKS, M.KIND_HANDLERS):
        raise ValueError(f"{source_rel} 는 플레이북·태스크 파일이 아닙니다 ({lf.kind})")
    text = lf.text
    bom = text.startswith("\ufeff")
    body = text[1:] if bom else text
    lines = body.splitlines()
    edits: list[Edit] = []
    inserts: dict[int, list[tuple[int, str]]] = {}
    auto: list[str] = []
    skipped: list[str] = []
    seen_edits: set[tuple[int, int, str]] = set()

    def add_edit(line_no: int, col: int, old: str, new: str) -> bool:
        key = (line_no, col, old)
        if key in seen_edits or old == new:
            return False
        seen_edits.add(key)
        edits.append(Edit(line_no, col, old, new))
        return True

    def add_insert(after_line_1based: int, indent: int, line_text: str) -> None:
        inserts.setdefault(after_line_1based - 1, []).append((indent, line_text))

    tasks = [t for t in project.all_tasks() + project.all_handlers() if t.file == source_rel]
    for task in tasks:
        node = task.node
        if node is None or node.kind != "map" or node.flow:
            continue
        if task.local_action_used or task.action_key_used:
            continue
        flow_value = task.module_value is not None and task.module_value.kind in ("map", "seq") \
            and task.module_value.flow
        if flow_value:
            skipped.append(f"{task.line}: 흐름 스타일 모듈 인자 — 사람이 고치세요")
            continue
        short = task.short or ""
        tpairs = _pairs_by_name(node)
        mpairs = _pairs_by_name(task.module_value) if task.module_value is not None \
            and task.module_value.kind == "map" else {}

        def arg_pair(name: str):
            return mpairs.get(name) or tpairs.get(name)

        # 1) 모듈 이름: 짧은 이름 → FQCN, shell(셸 기능 없음) → ansible.builtin.command
        rename_to: str | None = None
        reason: str | None = None
        if short == "shell" and task.module == "shell":
            cmd = task.cmd_text()
            if cmd and not audit_mod.SHELL_NEEDS.search(cmd) and "executable" not in task.args:
                rename_to = "ansible.builtin.command"
                reason = f"shell → command ({task.name or 'shell'})"
        if rename_to is None and task.module and not C.is_fqcn(task.module) \
                and task.module_resolved is not None and task.module_resolved.known:
            rename_to = task.module_resolved.fqcn or task.module
            reason = f"FQCN: {task.module} → {rename_to}"
        if rename_to and task.module in tpairs:
            key_node, _ = tpairs[task.module]
            if add_edit(key_node.line - 1, key_node.col - 1, key_node.raw, rename_to):
                auto.append(reason or "")
        # 2) mode 따옴표
        pair = arg_pair("mode")
        if pair is not None:
            key_node, value_node = pair
            if value_node.kind == "scalar" and value_node.is_int and isinstance(value_node.value, int):
                raw = (value_node.raw or "").strip()
                if raw.startswith("0") and len(raw) > 1 and all(ch in "01234567" for ch in raw):
                    digits = format(value_node.value, "o").zfill(4)
                elif all(ch in "01234567" for ch in raw):
                    digits = raw.zfill(4)
                else:
                    digits = ""
                if digits and add_edit(value_node.line - 1, value_node.col - 1, value_node.raw,
                                       _token_text(value_node, "'" + digits + "'")):
                    auto.append(f"mode 따옴표: {raw} → '{digits}'")
        # 3) state: latest → present
        pair = arg_pair("state")
        if pair is not None and (task.arg_text("state") or "").strip().lower() == "latest":
            key_node, value_node = pair
            if value_node.kind == "scalar" and add_edit(
                    value_node.line - 1, value_node.col - 1, value_node.raw,
                    _token_text(value_node, "present")):
                auto.append(f"state: latest → present ({task.name or short})")
        # 4) validate_certs: false → true
        pair = arg_pair("validate_certs")
        if pair is not None and task.arg_bool("validate_certs") is False:
            key_node, value_node = pair
            if value_node.kind == "scalar" and add_edit(
                    value_node.line - 1, value_node.col - 1, value_node.raw,
                    _token_text(value_node, "true")):
                auto.append(f"validate_certs: false → true ({task.name or short})")
        # 5) get_url http → https
        if short == "get_url":
            pair = arg_pair("url")
            if pair is not None:
                key_node, value_node = pair
                url = (Y.text_of(value_node) or "").strip()
                if url.lower().startswith("http://") and add_edit(
                        value_node.line - 1, value_node.col - 1, value_node.raw,
                        _token_text(value_node, "https://" + url[7:])):
                    auto.append(f"url http → https ({task.name or short})")
        # 6) 민감 설정 validate 추가 (모듈 인자가 블록 매핑일 때만)
        if short in ("template", "copy", "lineinfile") and task.module_value is not None \
                and task.module_value.kind == "map" and "validate" not in task.args \
                and task.module_value.pairs:
            dest = audit_mod._dest_path(task)
            targets = [C.VALIDATE_TARGETS[0]] if short == "lineinfile" else C.VALIDATE_TARGETS
            hit = audit_mod._validate_target(dest, targets)
            if hit:
                ko, command, _pattern = hit
                indent = task.module_value.pairs[0][1].col - 1
                add_insert(_last_line(task.module_value), indent, f"validate: '{command}'")
                auto.append(f"validate 추가: {ko} ({task.name or short})")
        # 7) 비밀 인자에 no_log: true — 태스크에 no_log 가 없을 때
        if not task.eff_no_log and "no_log" not in tpairs and short != "debug":
            secret_args = audit_mod._has_secret_arg(task)
            if secret_args and task.module_value is not None:
                indent = node.pairs[0][1].col - 1
                add_insert(_last_line(node), indent, "no_log: true")
                auto.append(f"no_log: true ({task.name or short})")

    # 적용 — 한 줄에 여러 편집이 있으면 열 뒤에서부터
    by_line: dict[int, list[Edit]] = {}
    for edit in edits:
        by_line.setdefault(edit.line, []).append(edit)
    out_lines = list(lines)
    for line_idx, items in by_line.items():
        line = out_lines[line_idx]
        for edit in sorted(items, key=lambda e: e.col, reverse=True):
            end = edit.col + len(edit.old)
            if line[edit.col:end] != edit.old:
                skipped.append(f"{line_idx + 1}: 토큰이 예상과 다르다 ({line[edit.col:end]!r} != {edit.old!r})")
                continue
            line = line[: edit.col] + edit.new + line[end:]
        out_lines[line_idx] = line
    # 삽입 — 뒤에서부터, 같은 줄이면 들여쓰기가 깊은 것(안쪽) 먼저
    for after_line in sorted(inserts.keys(), reverse=True):
        for indent, text_line in sorted(inserts[after_line], key=lambda t: -t[0]):
            out_lines.insert(after_line + 1, " " * indent + text_line)

    new_text = "\n".join(out_lines) + ("\n" if body.endswith("\n") else "")
    if bom:
        new_text = "\ufeff" + new_text
    auto = [a for a in auto if a]
    return {"text": new_text, "auto": auto, "skipped": skipped, "changed": new_text != text}


def clone_with(project: M.Project, replacements: dict[str, str]) -> M.Project:
    """파일 텍스트 일부를 바꾼 새 묶음을 메모리에 다시 만든다 (원본 그대로)."""
    new = M.Project(root=project.root)
    for lf in project.files:
        text = replacements.get(lf.rel, lf.text)
        M.add_text(new, text, lf.rel)
    M._rebuild_roles(new)
    M.build_plays(new)
    return new


def write_hardened_playbook(project: M.Project, source_rel: str, out_path: str | Path,
                            overwrite: bool = False) -> dict:
    """자동 수정본을 새 파일에 쓴다 → 다시 읽어 채점 → 전/후 비교."""
    out = Path(out_path).expanduser()
    if out.suffix.lower() not in ALLOWED_SUFFIXES:
        raise ValueError("출력은 .yml · .yaml 로 주세요")
    if out.exists() and not overwrite:
        raise FileExistsError(f"{out} 가 이미 있습니다 — 새 파일 경로를 주세요 (원본 덮어쓰기 거부)")
    before = audit_mod.audit_project(project)
    fixed = apply_auto_fixes(project, source_rel)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(fixed["text"], encoding="utf-8")
    after_project = clone_with(project, {source_rel: fixed["text"]})
    after = audit_mod.audit_project(after_project)
    return {
        "path": str(out), "source": source_rel,
        "auto": fixed["auto"], "skipped": fixed["skipped"], "changed": fixed["changed"],
        "before": before, "after": after, "diff": audit_mod.compare_audits(before, after),
        "after_project": after_project,
    }
