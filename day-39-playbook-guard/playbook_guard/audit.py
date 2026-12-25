"""규칙 엔진 — 플레이북 묶음 하나를 재서 점수·판정·걸린 규칙·검증 계획을 낸다.

실행하지 않는다. 읽고(파싱·상속·참조) 재고(규칙 132종) 셉니다. 모르는 것은 '확인(hold)' 으로 남겨
통과로 바꾸지 않습니다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import catalog as C
from . import model as M
from . import yaml11 as Y
from .rules import AREA_ORDER, BLOCK, HOLD, LABEL_KO, NOTE, PENALTY, RULES, WARN

SEVERITY_ORDER = {BLOCK: 0, HOLD: 1, WARN: 2, NOTE: 3}

SECRET_NAME_RE = re.compile(
    r"(password|passwd|secret|token|api[_-]?key|apikey|private[_-]?key|access[_-]?key|"
    r"credential|_pass$|^pass$|^passwd$|auth[_-]?token|auth[_-]?key|client[_-]?secret|"
    r"bearer|webhook_url|^dsn$|connection_string|become_pass|vault_pass)", re.IGNORECASE)
ANSIBLE_PASSWORD_KEYS = ("ansible_password", "ansible_ssh_pass", "ansible_ssh_password")
ANSIBLE_BECOME_KEYS = ("ansible_become_pass", "ansible_become_password", "ansible_vault_password",
                       "vault_password")
HASH_PREFIXES = ("$1$", "$2a$", "$2b$", "$2y$", "$5$", "$6$", "$y$", "$argon2", "$sha1$", "$md5$")
META_VALUES = frozenset({"flush_handlers", "refresh_inventory", "clear_facts", "clear_host_errors",
                         "end_host", "end_batch", "end_play", "noop", "reset_connection", "remove_host"})
COMMAND_METACHAR = re.compile(r"[|;&<>`]|\$\(")
SHELL_NEEDS = re.compile(r"[|;&<>`*?$~]|\$\(")
VERSION_KEYS = ("version", "min_ansible_version", "ansible_version", "collection_version",
                "python_version", "app_version", "release")
LOCALHOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
INSECURE_SSH_RE = re.compile(r"StrictHostKeyChecking\s*=\s*no|UserKnownHostsFile\s*=\s*/dev/null", re.I)


@dataclass
class Finding:
    rule: str
    detail: str
    file: str | None
    line: int | None
    severity: str
    title: str
    hint: str

    def as_dict(self) -> dict:
        return {"rule": self.rule, "severity": self.severity, "title": self.title,
                "detail": self.detail, "file": self.file, "line": self.line, "hint": self.hint}


@dataclass
class AuditResult:
    findings: list[Finding] = field(default_factory=list)
    score: int = 100
    verdict: str = "pass"      # pass | warn | hold
    counts: dict = field(default_factory=dict)
    area_counts: dict = field(default_factory=dict)

    @property
    def rules_hit(self) -> set[str]:
        return {f.rule for f in self.findings}

    @property
    def blocks(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == BLOCK]

    @property
    def warns(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == WARN]

    @property
    def notes(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == NOTE]

    @property
    def holds(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == HOLD]

    def verdict_ko(self) -> str:
        return {"pass": "통과", "warn": "주의", "hold": "보류"}[self.verdict]

    def summary_line(self) -> str:
        c = self.counts
        return (f"점수 {self.score}/100 · 판정 {self.verdict_ko()} "
                f"(막음 {c.get(BLOCK, 0)} · 주의 {c.get(WARN, 0)} · 참고 {c.get(NOTE, 0)} · "
                f"확인 {c.get(HOLD, 0)})")

    def as_dict(self) -> dict:
        return {"score": self.score, "verdict": self.verdict, "verdict_ko": self.verdict_ko(),
                "counts": dict(self.counts), "area_counts": dict(self.area_counts),
                "findings": [f.as_dict() for f in self.findings]}

    def by_severity(self) -> list[Finding]:
        return sorted(self.findings, key=lambda f: (SEVERITY_ORDER.get(f.severity, 9), f.rule))


def _finding(rule_id: str, detail: str, *, file: str | None = None, line: int | None = None) -> Finding:
    rule = RULES[rule_id]
    return Finding(rule=rule.id, detail=detail, file=file, line=line, severity=rule.severity,
                   title=rule.title, hint=rule.hint)


def _tfind(rule_id: str, detail: str, task: M.Task) -> Finding:
    return _finding(rule_id, detail, file=task.file, line=task.line)


def _all_tasks(project: M.Project) -> list[M.Task]:
    return project.all_tasks() + project.all_handlers()


def _is_literal(node: Y.Node | None) -> bool:
    if node is None or node.kind != "scalar":
        return False
    value = Y.text_of(node)
    if value is None or not value.strip():
        return False
    if "{{" in value or "{%" in value:
        return False
    if value.strip().startswith(("!vault", "$ANSIBLE_VAULT")):
        return False
    if value.strip().startswith("vault_"):
        return False
    if "lookup(" in value:
        return False
    return True


def _scalar_texts(node: Y.Node | None) -> list[str]:
    if node is None:
        return []
    out: list[str] = []
    if hasattr(node, "scalars"):
        for scalar in node.scalars():
            if scalar.kind == "scalar" and scalar.value is not None:
                out.append(str(scalar.value))
    elif isinstance(getattr(node, "value", None), str):
        out.append(node.value)
    return out


def _pretty(node: Y.Node | None, limit: int = 36) -> str:
    if node is None:
        return ""
    if node.kind == "scalar":
        text = Y.text_of(node) or ""
    elif node.kind == "seq":
        text = "[" + ", ".join(_pretty(i, 16) for i in node.items) + "]"
    else:
        text = "{" + ", ".join(f"{k}: {_pretty(v, 16)}" for k, _, v in node.pairs) + "}"
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _mode_octal(node: Y.Node | None) -> int | None:
    if node is None or node.kind != "scalar":
        return None
    if node.is_int and isinstance(node.value, int):
        return node.value
    text = (Y.text_of(node) or "").strip()
    if re.fullmatch(r"0?[0-7]{3,4}", text):
        return int(text, 8)
    return None


# ===================================================================== parse
_ANSIBLE_DIRS = frozenset({"roles", "playbooks", "tasks", "handlers", "vars", "defaults", "meta",
                           "group_vars", "host_vars", "inventory"})
_NOT_ANSIBLE_DIRS = frozenset({".github", "manifests", "charts", "helm", "k8s", "kubernetes",
                               "gitlab-ci", ".gitlab", "terraform", "packer", "docker"})


def _likely_ansible_path(rel: str) -> bool:
    parts = rel.lower().split("/")
    if any(part in _NOT_ANSIBLE_DIRS for part in parts[:-1]):
        return False
    if len(parts) == 1:
        return True
    return any(part in _ANSIBLE_DIRS for part in parts[:-1])


def audit_parse(project: M.Project) -> list[Finding]:
    out: list[Finding] = []
    relevant = {M.KIND_PLAYBOOK, M.KIND_TASKS, M.KIND_HANDLERS, M.KIND_DEFAULTS, M.KIND_VARS,
                M.KIND_META, M.KIND_ARGUMENT_SPECS, M.KIND_REQUIREMENTS}
    for rel, issue in project.load_issues:
        lf = project.by_rel.get(rel)
        if lf is not None and lf.kind not in relevant:
            if issue.rule != "parse-empty" and not _likely_ansible_path(rel):
                continue
        if issue.rule in RULES:
            out.append(_finding(issue.rule, issue.detail, file=rel, line=issue.line))
    for lf in project.files:
        doc = lf.doc
        if doc is None or doc.root is None or not doc.ok():
            continue
        if lf.kind == M.KIND_PLAYBOOK:
            if doc.root.kind != "seq":
                out.append(_finding("parse-not-list", "플레이북 최상위가 목록이 아니다", file=lf.rel,
                                    line=doc.root.line))
            else:
                for item in doc.root.items:
                    if item.kind != "map":
                        out.append(_finding("parse-item-not-map", f"목록 항목이 {item.kind} 이다",
                                            file=lf.rel, line=item.line))
        elif lf.kind in (M.KIND_TASKS, M.KIND_HANDLERS):
            if doc.root.kind != "seq":
                out.append(_finding("parse-not-list", "태스크 파일 최상위가 목록이 아니다",
                                    file=lf.rel, line=doc.root.line))
            else:
                for item in doc.root.items:
                    if item.kind != "map":
                        out.append(_finding("parse-item-not-map", f"목록 항목이 {item.kind} 이다",
                                            file=lf.rel, line=item.line))
    for play in project.plays:
        if play.import_playbook is not None:
            continue
        for key, line in play.unknown_keys:
            out.append(_finding("parse-unknown-play-key", f"플레이에 모르는 키 `{key}`",
                                file=play.file, line=line))
        if play.missing_hosts:
            out.append(_finding("parse-missing-hosts", "플레이에 `hosts:` 가 없다",
                                file=play.file, line=play.line))
        if play.empty:
            out.append(_finding("parse-play-empty", f"플레이 `{play.name or '(이름 없음)'}` 에 태스크·역할이 없다",
                                file=play.file, line=play.line))
    return out


# ===================================================================== yaml11
def _version_key(key: str) -> bool:
    low = key.lower()
    return low in VERSION_KEYS or low.endswith("_version") or low.endswith("version")


def audit_yaml11(project: M.Project) -> list[Finding]:
    out: list[Finding] = []
    for task in _all_tasks(project):
        for key, node in task.args.items():
            for scalar in node.scalars():
                if scalar.kind != "scalar":
                    continue
                raw = (scalar.raw or "").strip()
                if key == "mode" and scalar.is_int and isinstance(scalar.value, int):
                    if re.fullmatch(r"0[0-7]+", raw):
                        out.append(_tfind("yaml11-mode-octal-int",
                                          f"mode: {raw} → 정수 {scalar.value} (8진 의미) — `'{raw}'` 로 따옴표", task))
                    elif re.fullmatch(r"[0-7]{3,4}", raw) and not raw.startswith("0"):
                        out.append(_tfind("yaml11-mode-bare-int",
                                          f"mode: {raw} → 10진 정수 {scalar.value}(0o{scalar.value:o}) — `'0{raw}'`", task))
                if scalar.is_int and ":" in raw:
                    out.append(_tfind("yaml11-sexagesimal",
                                      f"`{key}: {raw}` → 정수 {scalar.value} (60진) — 따옴표로 문자열", task))
                if scalar.is_bool:
                    if key == "state":
                        out.append(_tfind("yaml11-bool-as-state",
                                          f"state: {raw} → {str(scalar.value).lower()}", task))
                    elif key in C.STRING_ARG_KEYS:
                        if raw == "NO":
                            out.append(_tfind("yaml11-norway", f"`{key}: NO` → false", task))
                        else:
                            out.append(_tfind("yaml11-bool-as-string",
                                              f"`{key}: {raw}` → {str(scalar.value).lower()} — 따옴표로 문자열", task))
                if scalar.is_float and _version_key(key) and re.fullmatch(r"\d+\.\d+0", raw):
                    out.append(_tfind("yaml11-version-float",
                                      f"`{key}: {raw}` → 실수 {scalar.value} — `'{raw}'` 로 따옴표", task))
                if key in C.REQUIRED_ISH_ARGS and scalar.is_null:
                    out.append(_tfind("yaml11-empty-value", f"`{key}:` 값이 비어 null", task))
    # 변수 파일·역할 기본값·메타의 버전 실수
    for rel, mapping in project.var_files:
        for key, node in mapping.items():
            if node.kind == "scalar" and getattr(node, "is_float", False) and _version_key(key):
                raw = (node.raw or "").strip()
                if re.fullmatch(r"\d+\.\d+0", raw):
                    out.append(_finding("yaml11-version-float",
                                        f"`{key}: {raw}` → 실수 {node.value} — `'{raw}'` 로 따옴표",
                                        file=rel, line=getattr(node, "line", None) or None))
    return out


# ===================================================================== play
def audit_play(project: M.Project) -> list[Finding]:
    out: list[Finding] = []
    for play in project.plays:
        if play.import_playbook is not None:
            continue
        hosts = (play.hosts or "").strip()
        low = hosts.lower()
        if low in ("all", "*") or re.search(r"(^|[:,])all($|[:,])", low):
            out.append(_finding("play-hosts-all", f"hosts: {hosts}", file=play.file, line=play.line))
        if not play.name:
            out.append(_finding("play-name-missing", "플레이 name 없음", file=play.file, line=play.line))
        if play.strategy and play.strategy.lower() == "free":
            out.append(_finding("play-strategy-free", f"strategy: {play.strategy}", file=play.file, line=play.line))
        if play.remote_user and play.remote_user.strip().lower() == "root":
            out.append(_finding("play-remote-user-root", "remote_user: root", file=play.file, line=play.line))
        if (play.connection or "").lower() == "local" and play.become:
            out.append(_finding("play-connection-local-become", "connection: local + become: true",
                                file=play.file, line=play.line))
        if play.gather_facts is False:
            out.append(_finding("play-gather-facts-false", "gather_facts: false", file=play.file, line=play.line))
        if play.max_fail_percentage is not None and str(play.max_fail_percentage).strip() == "0":
            out.append(_finding("play-max-fail-percentage-zero", "max_fail_percentage: 0",
                                file=play.file, line=play.line))
        if play.vars_prompt:
            out.append(_finding("play-vars-prompt", "vars_prompt", file=play.file, line=play.line))
        if project.inventories and hosts and not any(h in LOCALHOSTS for h in
                                                     re.split(r"[:,]", hosts)):
            matched = project.match_hosts(hosts)
            inventory_known = bool(project.match_hosts("all"))
            if not matched and inventory_known and "{{" not in hosts and "$" not in hosts:
                out.append(_finding("play-hosts-unknown-group", f"hosts: {hosts} — 인벤토리에 없다",
                                    file=play.file, line=play.line))
            elif len(matched) >= 2 and not play.serial:
                out.append(_finding("play-serial-missing",
                                    f"hosts: {hosts} ({len(matched)}대) · serial 없음",
                                    file=play.file, line=play.line))
    return out


# ===================================================================== become
def audit_become(project: M.Project) -> list[Finding]:
    out: list[Finding] = []
    for play in project.plays:
        if play.import_playbook is not None:
            continue
        if play.become is True:
            out.append(_finding("become-play-level", "플레이 전체 become: true",
                                file=play.file, line=play.line))
    for task in _all_tasks(project):
        short = task.short
        if task.eff_become:
            if task.become_from == "task" and short in C.NO_ROOT_MODULES:
                out.append(_tfind("become-pointless", f"become: true 인데 `{short}` 는 root 가 필요 없다", task))
            if (task.eff_become_method or "").lower() == "su":
                out.append(_tfind("become-method-su", "become_method: su", task))
            if not task.eff_become_user:
                out.append(_tfind("become-user-missing", "become: true · become_user 없음 → root", task))
            if (task.eff_delegate_to or "").strip().lower() in LOCALHOSTS:
                out.append(_tfind("become-delegate-local",
                                  f"delegate_to: {task.eff_delegate_to} + become", task))
        if task.become_user == "root" and task.eff_become:
            out.append(_tfind("become-user-root", "become_user: root", task))
    # become 비밀번호가 변수 파일·플레이 vars 에 평문
    for rel, mapping in project.var_files:
        for key, node in mapping.items():
            low = key.lower()
            if low in ANSIBLE_BECOME_KEYS or low in ("ansible_sudo_pass", "become_pass"):
                if _is_literal(node):
                    out.append(_finding("become-password-plain", f"`{key}` 평문 — 값은 출력하지 않습니다",
                                        file=rel, line=getattr(node, "line", None) or None))
    for play in project.plays:
        for key, node in play.effective_vars.items():
            low = key.lower()
            if (low in ANSIBLE_BECOME_KEYS or low in ("ansible_sudo_pass", "become_pass")) and _is_literal(node):
                out.append(_finding("become-password-plain", f"`{key}` 평문", file=play.file, line=play.line))
    return out


# ===================================================================== task
def _when_has_braces(task: M.Task) -> bool:
    for node in task.when:
        if any("{{" in text for text in _scalar_texts(node)):
            return True
    return False


def _is_false_literal(node: Y.Node | None) -> bool:
    if node is None:
        return False
    if node.kind == "scalar":
        if node.is_bool and node.value is False:
            return True
        text = (Y.text_of(node) or "").strip().lower()
        return text in ("false", "no", "off")
    return False


def _is_true_literal(node: Y.Node | None) -> bool:
    if node is None or node.kind != "scalar":
        return False
    if node.is_bool and node.value is True:
        return True
    return (Y.text_of(node) or "").strip().lower() in ("true", "yes", "on")


def audit_task(project: M.Project) -> list[Finding]:
    out: list[Finding] = []
    for task in _all_tasks(project):
        if not task.is_handler and not task.name:
            out.append(_tfind("task-name-missing", "(name 없음)", task))
        if task.ignore_errors is True:
            out.append(_tfind("task-ignore-errors", "ignore_errors: true", task))
        if _is_false_literal(task.failed_when):
            out.append(_tfind("task-failed-when-false", f"failed_when: {_pretty(task.failed_when)}", task))
        if _is_false_literal(task.changed_when):
            out.append(_tfind("task-changed-when-false", "changed_when: false", task))
        if task.check_mode is False:
            out.append(_tfind("task-check-mode-false", "check_mode: false", task))
        if _when_has_braces(task):
            out.append(_tfind("task-when-braces", "when 에 {{ }}", task))
        if task.with_keyword:
            out.append(_tfind("task-with-items", task.with_keyword, task))
        if task.until is not None and task.retries is None:
            out.append(_tfind("task-until-no-retries", "until 인데 retries 없음 (기본 3회)", task))
        if (task.retries is not None or task.delay is not None) and task.until is None:
            out.append(_tfind("task-retries-without-until", "retries/delay 인데 until 없음", task))
        if task.local_action_used:
            out.append(_tfind("task-local-action", "local_action", task))
        if task.action_key_used:
            out.append(_tfind("task-action-key", "action: 키", task))
        if task.ignore_unreachable is True:
            out.append(_tfind("task-ignore-unreachable", "ignore_unreachable: true", task))
        # 모듈 키 개수
        if task.node is not None and task.node.kind == "map":
            module_keys = [k for k in task.node.keys()
                           if k not in M.NON_MODULE_KEYS and k not in ("action", "local_action")]
            if len(module_keys) > 1:
                out.append(_tfind("task-multiple-modules", " · ".join(module_keys), task))
            if task.module is None and not module_keys:
                out.append(_tfind("task-no-module", "모듈이 없다", task))
        elif task.module is None:
            out.append(_tfind("task-no-module", "모듈이 없다", task))
        if task.short == "meta" and task.meta_value is not None and task.meta_value.strip() not in META_VALUES:
            out.append(_tfind("task-meta-unknown", f"meta: {task.meta_value.strip()}", task))
        if task.register:
            lf = project.by_rel.get(task.file)
            text = lf.text if lf is not None else ""
            uses = len(re.findall(r"\b" + re.escape(task.register) + r"\b", text))
            if uses <= 1:
                out.append(_tfind("task-register-unused", f"register: {task.register}", task))
        if task.async_node is not None and task.poll_node is not None \
                and (Y.text_of(task.poll_node) or "").strip() == "0":
            out.append(_tfind("task-async-poll-zero", "async + poll: 0", task))
    return out


# ===================================================================== module
def _dest_path(task: M.Task) -> str | None:
    for key in ("dest", "path", "name"):
        text = task.arg_text(key)
        if text:
            return text
    return None


def _validate_target(dest: str | None, targets: list[tuple[str, str, str]]) -> tuple[str, str, str] | None:
    if not dest:
        return None
    for pattern, ko, command in targets:
        if re.search(pattern, dest, re.IGNORECASE):
            return ko, command, pattern
    return None


def _secret_arg_nodes(task: M.Task):
    yield from task.args.items()


def _has_secret_arg(task: M.Task) -> list[str]:
    found: list[str] = []
    for key, node in task.args.items():
        low = key.lower()
        if low in C.SECRET_ARG_KEYS or SECRET_NAME_RE.search(low):
            found.append(key)
    return found


def audit_module(project: M.Project) -> list[Finding]:
    out: list[Finding] = []
    unknown: dict[str, list[M.Task]] = {}
    for task in _all_tasks(project):
        if task.module is None:
            continue
        resolved = task.module_resolved
        short = task.short or ""
        if resolved is not None and not resolved.known:
            unknown.setdefault(task.module, []).append(task)
            continue
        if short == "include":
            out.append(_tfind("module-include-removed", "include — 제거됨 (2.16+)", task))
        if not C.is_fqcn(task.module):
            if short in C.LEGACY_ONLY_SHORT:
                out.append(_tfind("module-unqualified", f"`{task.module}` → {C.resolve_module(task.module).fqcn}", task))
            else:
                out.append(_tfind("module-unqualified", f"`{task.module}` → ansible.builtin.{short}", task))
        cmd = task.cmd_text()
        if short == "command":
            if COMMAND_METACHAR.search(cmd):
                out.append(_tfind("module-command-metachar",
                                  f"command 에 셸 연산자: {_pretty(task.free_form_node) if task.free_form_node else cmd}", task))
            if re.search(r"(^|[\s=\"'])~/", cmd):
                out.append(_tfind("module-command-tilde", "command 인자의 ~", task))
        elif short == "shell":
            if cmd and not SHELL_NEEDS.search(cmd):
                out.append(_tfind("module-shell-where-command", f"shell 인데 셸 기능 없음: {cmd[:40]}", task))
            if "|" in cmd and "||" not in cmd and "pipefail" not in cmd \
                    and (task.arg_text("executable") or "") not in ("/bin/bash", "/usr/bin/bash", "bash"):
                out.append(_tfind("module-shell-pipe-no-pipefail", "파이프 + pipefail 없음", task))
        elif short == "raw":
            out.append(_tfind("module-raw", "raw", task))
        elif short == "script":
            out.append(_tfind("module-script", "script", task))
        state = (task.arg_text("state") or "").strip().lower()
        if state == "latest":
            out.append(_tfind("module-state-latest", f"{short}: state=latest", task))
        if short == "apt":
            upgrade = (task.arg_text("upgrade") or "").strip().lower()
            if upgrade in ("yes", "true", "safe", "full", "dist"):
                out.append(_tfind("module-apt-upgrade", f"apt: upgrade={upgrade}", task))
        mode = _mode_octal(task.arg("mode"))
        if mode is not None and (mode & 0o002):
            out.append(_tfind("module-file-world-writable", f"mode {mode:04o}", task))
        if task.arg_bool("recurse") is True and any(k in task.args for k in ("mode", "owner", "group")):
            out.append(_tfind("module-file-recurse-mode", "recurse: yes + 권한/소유자", task))
        dest = _dest_path(task)
        if short in ("template", "copy"):
            hit = _validate_target(dest, C.VALIDATE_TARGETS)
            if hit and "validate" not in task.args:
                rule_id = "module-template-no-validate" if short == "template" else "module-copy-no-validate"
                out.append(_tfind(rule_id, f"{short} → {dest} · validate 없음 (예: {hit[1]})", task))
            if "mode" not in task.args and dest and not dest.startswith("/tmp/"):
                out.append(_tfind("module-file-mode-missing", f"{short} → {dest} · mode 없음", task))
        if short == "file" and state in ("touch", "file", "directory", "hard", "link") \
                and "mode" not in task.args and dest and not dest.startswith("/tmp/"):
            out.append(_tfind("module-file-mode-missing", f"file({state}) → {dest} · mode 없음", task))
        if short == "lineinfile":
            hit = _validate_target(dest, [C.VALIDATE_TARGETS[0]])
            if hit and "validate" not in task.args:
                out.append(_tfind("module-lineinfile-sudoers-validate", f"lineinfile → {dest} · validate 없음", task))
            if "regexp" not in task.args and state != "absent":
                out.append(_tfind("module-lineinfile-no-regexp", f"lineinfile → {dest}", task))
        if short == "get_url":
            url = (task.arg_text("url") or "").strip().lower()
            if url.startswith("http://"):
                out.append(_tfind("module-get-url-http", f"url: {task.arg_text('url')}", task))
            if dest and re.search(r"\.(deb|rpm|tar\.gz|tgz|zip|sh|bin|exe|run)$", dest, re.I) \
                    and "checksum" not in task.args:
                out.append(_tfind("module-get-url-no-checksum", f"get_url → {dest} · checksum 없음", task))
        if task.arg_bool("validate_certs") is False:
            out.append(_tfind("module-tls-verify-off", f"{short}: validate_certs: false", task))
        if short == "unarchive" and task.arg_bool("remote_src") is True:
            out.append(_tfind("module-unarchive-remote-src", f"unarchive → {dest}", task))
        if short == "user" and "password" in task.args:
            pwd = (task.arg_text("password") or "").strip()
            if pwd and not pwd.startswith(HASH_PREFIXES) and "{{" not in pwd:
                out.append(_tfind("module-user-password-plain", "user: password 평문", task))
        if short == "cron" and not (task.arg_text("name") or "").strip():
            out.append(_tfind("module-cron-no-name", "cron: name 없음", task))
        if short == "debug" and "msg" not in task.args and "var" not in task.args:
            out.append(_tfind("module-debug-empty", "debug: msg·var 없음", task))
        if short in ("command", "shell"):
            chdir = (task.arg_text("chdir") or "").strip()
            if chdir and not chdir.startswith("/") and "{{" not in chdir:
                out.append(_tfind("module-command-chdir-relative", f"chdir: {chdir}", task))
    for name, tasks in sorted(unknown.items()):
        first = tasks[0]
        out.append(_finding("module-unknown", f"`{name}` ×{len(tasks)} — 카탈로그 밖",
                            file=first.file, line=first.line))
    return out


# ===================================================================== idempotency
def audit_idempotency(project: M.Project) -> list[Finding]:
    out: list[Finding] = []
    for task in project.all_tasks():
        short = task.short or ""
        if short in C.COMMAND_FAMILY:
            has_bound = any(k in task.args for k in ("creates", "removes"))
            if not has_bound and task.changed_when is None:
                out.append(_tfind("idem-command-no-creates",
                                  f"{short}: creates·removes·changed_when 없음", task))
        if _is_true_literal(task.changed_when):
            out.append(_tfind("idem-changed-when-true", "changed_when: true", task))
        if short == "copy" and "content" in task.args:
            out.append(_tfind("idem-copy-content", "copy: content:", task))
        if short == "unarchive" and "creates" not in task.args:
            out.append(_tfind("idem-unarchive-no-creates", "unarchive: creates 없음", task))
        if short == "git" and "version" not in task.args:
            out.append(_tfind("idem-git-head", f"git: {task.arg_text('repo') or ''} · version 없음", task))
        if short == "pip" and "requirements" not in task.args:
            names = _scalar_texts(task.arg("name"))
            items = [n.strip() for n in names if n.strip()]
            if items and any("==" not in item and ">=" not in item and "{{" not in item for item in items):
                out.append(_tfind("idem-pip-unpinned", f"pip: {', '.join(items)[:40]}", task))
        if short == "file" and (task.arg_text("state") or "").strip().lower() == "touch":
            out.append(_tfind("idem-file-touch", f"file: state=touch {_dest_path(task) or ''}", task))
    return out


# ===================================================================== secret
def audit_secret(project: M.Project) -> list[Finding]:
    out: list[Finding] = []
    # 변수 파일 (group_vars·host_vars·역할 defaults/vars)
    for rel, mapping in project.var_files:
        for key, node in mapping.items():
            if SECRET_NAME_RE.search(key) and _is_literal(node):
                out.append(_finding("secret-var-plaintext", f"`{key}` 평문 — 값은 출력하지 않습니다",
                                    file=rel, line=getattr(node, "line", None) or None))
    # 인벤토리: become·vault 비밀번호
    for inv in project.inventories:
        source = inv.source
        for host, hvars in inv.host_vars.items():
            for key, value in hvars.items():
                if key.lower() in ANSIBLE_BECOME_KEYS and value and not value.startswith("{{"):
                    out.append(_finding("secret-inventory-plaintext", f"{host}: `{key}` 평문", file=source))
        for group, gvars_ in inv.group_vars.items():
            for key, value in gvars_.items():
                if key.lower() in ANSIBLE_BECOME_KEYS and value and not value.startswith("{{"):
                    out.append(_finding("secret-inventory-plaintext", f"{group}:vars `{key}` 평문", file=source))
    # 플레이 vars·태스크 인자
    register_secret: dict[str, bool] = {}
    for task in project.all_tasks():
        secret_args = _has_secret_arg(task)
        if task.register:
            register_secret[task.register] = bool(secret_args) or \
                any(SECRET_NAME_RE.search(s) for s in _scalar_texts(task.arg("password")))
    for play in project.plays:
        for key, node in play.vars.items():
            if SECRET_NAME_RE.search(key) and _is_literal(node):
                out.append(_finding("secret-inline-plaintext", f"플레이 vars `{key}` 평문",
                                    file=play.file, line=getattr(node, "line", play.line)))
    for task in _all_tasks(project):
        short = task.short or ""
        secret_args = _has_secret_arg(task)
        if short != "user":
            for key in secret_args:
                node = task.args[key]
                if _is_literal(node):
                    out.append(_tfind("secret-inline-plaintext",
                                      f"`{key}` 평문 — 값은 출력하지 않습니다", task))
        # debug 가 비밀을 찍는다
        if short == "debug":
            texts = _scalar_texts(task.arg("var")) + _scalar_texts(task.arg("msg"))
            for text in texts:
                if SECRET_NAME_RE.search(text):
                    out.append(_tfind("secret-debug-secret", f"debug: {_pretty(task.arg('var') or task.arg('msg'))}", task))
                    break
                hits = [name for name, is_secret in register_secret.items()
                        if is_secret and re.search(r"\b" + re.escape(name) + r"\b", text)]
                if hits:
                    out.append(_tfind("secret-debug-secret", f"debug 가 비밀 register `{hits[0]}` 를 찍는다", task))
                    break
        if short == "set_fact":
            for key, node in task.args.items():
                if SECRET_NAME_RE.search(key) and (_is_literal(node) or any(
                        SECRET_NAME_RE.search(t) for t in _scalar_texts(node))):
                    out.append(_tfind("secret-set-fact-secret", f"set_fact: {key}", task))
                    break
        if secret_args and not task.eff_no_log and short != "debug":
            if "no_log" not in (task.node.keys() if task.node is not None else []):
                out.append(_tfind("secret-no-log-missing", f"비밀 인자 {', '.join(secret_args)} · no_log 없음", task))
        # environment 에 비밀
        for env_node in list(task.eff_environment):
            if env_node.kind != "map":
                continue
            for key in env_node.keys():
                low = key.lower()
                if low in C.SECRET_ARG_KEYS or SECRET_NAME_RE.search(low):
                    out.append(_tfind("secret-environment-secret", f"environment: {key}", task))
        if short == "uri":
            headers = task.arg("headers")
            if headers is not None and any("authorization" in t.lower() for t in _scalar_texts(headers) + headers.keys()
                                           if isinstance(t, str)) and not task.eff_no_log:
                out.append(_tfind("secret-uri-auth-header", "uri: headers Authorization · no_log 없음", task))
    # 파일 본문 스캔 — 개인키·lookup('pipe')
    for lf in project.files:
        if lf.doc is None or lf.doc.root is None:
            continue
        for scalar in lf.doc.root.scalars():
            if scalar.kind != "scalar" or not isinstance(scalar.value, str):
                continue
            if "PRIVATE KEY-----" in scalar.value:
                out.append(_finding("secret-private-key-inline", "개인키 본문이 파일에 있다",
                                    file=lf.rel, line=scalar.line))
            if "lookup('pipe'" in scalar.value or 'lookup("pipe"' in scalar.value \
                    or "lookup('pipe', " in scalar.value:
                out.append(_finding("secret-lookup-pipe", "lookup('pipe', …)", file=lf.rel, line=scalar.line))
    return out


# ===================================================================== handler
def audit_handler(project: M.Project) -> list[Finding]:
    out: list[Finding] = []
    for play in project.plays:
        if play.import_playbook is not None:
            continue
        names: dict[str, list[M.Task]] = {}
        topics: set[str] = set()
        for handler in play.handlers:
            if not handler.name:
                out.append(_tfind("handler-name-missing", "핸들러 name 없음", handler))
            else:
                names.setdefault(handler.name, []).append(handler)
            topics.update(handler.listen)
        for name, items in names.items():
            if len(items) > 1:
                out.append(_tfind("handler-duplicate-name", f"핸들러 `{name}` ×{len(items)}", items[1]))
        notified: set[str] = set()
        unverifiable = bool(play.unresolved_roles or play.dynamic_refs)
        for task in list(play.tasks) + list(play.handlers):
            for name, line in task.notify:
                if name in names or name in topics:
                    notified.add(name)
                elif not unverifiable:
                    out.append(_finding("handler-notify-missing", f"notify: {name} — 핸들러 없음",
                                        file=task.file, line=line))
            for name, line in task.notify_dynamic:
                out.append(_finding("handler-notify-dynamic", f"notify: {name}", file=task.file, line=line))
        for name, items in names.items():
            if name in notified:
                continue
            listens = [t for t in items[0].listen if t in {n for task in list(play.tasks) + list(play.handlers)
                                                          for n, _ in task.notify}]
            if listens:
                continue
            out.append(_tfind("handler-unused", f"핸들러 `{name}` 를 notify 하는 곳이 없다", items[0]))
    return out


# ===================================================================== dependency
def _req_entries(doc: Y.Document) -> list[tuple[str, str | None]]:
    out: list[tuple[str, str | None]] = []
    if doc.root is None or doc.root.kind != "map":
        return out
    for section in ("roles", "collections"):
        for item in Y.sequence_items(Y.plain_map(doc.root).get(section)):
            if item.kind == "scalar":
                out.append((Y.text_of(item) or "", None))
            elif item.kind == "map":
                mapping = Y.plain_map(item)
                name = Y.text_of(mapping.get("name")) or Y.text_of(mapping.get("src")) or ""
                version = Y.text_of(mapping.get("version"))
                out.append((name, version))
    return out


def audit_dependency(project: M.Project) -> list[Finding]:
    out: list[Finding] = []
    for file_rel, line, role_name in project.unresolved_roles:
        out.append(_finding("dep-role-not-in-bundle", f"역할 `{role_name}` — 이 묶음에 없다",
                            file=file_rel, line=line))
    for name, role in project.roles.items():
        meta = role.get(M.KIND_META)
        if meta is None:
            out.append(_finding("dep-role-no-meta", f"역할 `{name}` · meta/main.yml 없음", file=role.base))
        elif meta.doc is not None and meta.doc.root is not None:
            galaxy = Y.plain_map(Y.plain_map(meta.doc.root).get("galaxy_info"))
            if not Y.sequence_items(galaxy.get("platforms")):
                out.append(_finding("dep-role-meta-no-platforms", f"역할 `{name}` · platforms 없음",
                                    file=meta.rel))
            if galaxy.get("min_ansible_version") is None:
                out.append(_finding("dep-role-meta-no-min-version", f"역할 `{name}` · min_ansible_version 없음",
                                    file=meta.rel))
        if role.get(M.KIND_TASKS) is not None:
            if role.get(M.KIND_DEFAULTS) is None:
                out.append(_finding("dep-role-defaults-missing", f"역할 `{name}` · defaults/main.yml 없음",
                                    file=role.base))
            if role.get(M.KIND_ARGUMENT_SPECS) is None:
                out.append(_finding("dep-role-argument-specs-missing",
                                    f"역할 `{name}` · meta/argument_specs.yml 없음", file=role.base))
    req = project.requirements
    if req is not None and req.doc is not None:
        for name, version in _req_entries(req.doc):
            if version is None or not version.strip():
                out.append(_finding("dep-req-unpinned", f"`{name}` — version 없음", file=req.rel))
    elif project.unresolved_roles:
        out.append(_finding("dep-req-missing", "외부 역할을 쓰는데 requirements.yml 이 없다",
                            file=project.unresolved_roles[0][0], line=project.unresolved_roles[0][1]))
    for file_rel, line, kind, target in project.missing_refs:
        out.append(_finding("dep-ref-missing-file", f"{kind} → {target}", file=file_rel, line=line))
    for file_rel, line, target in project.dynamic_refs:
        out.append(_finding("dep-ref-dynamic", f"`{target}` — 변수 경로", file=file_rel, line=line))
    return out


# ===================================================================== config
def _cfg_get(project: M.Project, section: str, key: str) -> str | None:
    if not project.config:
        return None
    sec = project.config.get(section) or {}
    return sec.get(key)


def audit_config(project: M.Project) -> list[Finding]:
    out: list[Finding] = []
    cfg_file = project.config_file
    if project.config is None:
        if project.plays:
            out.append(_finding("cfg-missing", "ansible.cfg 없음"))
    else:
        rel = cfg_file.rel if cfg_file else None
        hkc = _cfg_get(project, "defaults", "host_key_checking")
        if hkc is not None and hkc.strip().lower() in ("false", "no", "off", "0"):
            out.append(_finding("cfg-host-key-checking-off", f"host_key_checking = {hkc}", file=rel))
        ru = _cfg_get(project, "defaults", "remote_user")
        if ru is not None and ru.strip().lower() == "root":
            out.append(_finding("cfg-remote-user-root", "remote_user = root", file=rel))
        inv_path = _cfg_get(project, "defaults", "inventory")
        if inv_path and "{{" not in inv_path:
            candidate = inv_path.split(",")[0].strip()
            if candidate and not candidate.startswith("/"):
                if M.join_rel("", candidate) not in project.by_rel and project.inventory is None:
                    out.append(_finding("cfg-inventory-missing", f"inventory = {candidate}", file=rel))
            elif project.inventory is None:
                out.append(_finding("cfg-inventory-missing", f"inventory = {candidate}", file=rel))
        vpf = _cfg_get(project, "defaults", "vault_password_file")
        if vpf and "{{" not in vpf and M.join_rel("", vpf) not in project.by_rel:
            out.append(_finding("cfg-vault-password-file-missing", f"vault_password_file = {vpf}", file=rel))
        # SSH 인자
        for sec_name, sec in (project.config or {}).items():
            for key, value in sec.items():
                if INSECURE_SSH_RE.search(value):
                    out.append(_finding("cfg-ssh-args-insecure", f"[{sec_name}] {key}: {value[:60]}", file=rel))
    # 인벤토리·변수에 SSH 인자
    for inv in project.inventories:
        for host, hvars in list(inv.host_vars.items()) + [("group_vars", gv) for gv in inv.group_vars.values()]:
            for key, value in hvars.items():
                if key.startswith("ansible_ssh_common_args") or key.startswith("ansible_ssh_args"):
                    if INSECURE_SSH_RE.search(value):
                        out.append(_finding("cfg-ssh-args-insecure", f"{host}: {key}", file=inv.source))
        for host, hvars in inv.host_vars.items():
            user = (hvars.get("ansible_user") or "").strip().lower()
            if user == "root":
                out.append(_finding("inv-root-user", f"{host}: ansible_user=root", file=inv.source))
            for key in ANSIBLE_PASSWORD_KEYS:
                value = (hvars.get(key) or "").strip()
                if value and not value.startswith("{{"):
                    out.append(_finding("inv-plaintext-password", f"{host}: `{key}` 평문", file=inv.source))
        for group, gvars_ in inv.group_vars.items():
            if (gvars_.get("ansible_user") or "").strip().lower() == "root":
                out.append(_finding("inv-root-user", f"{group}:vars ansible_user=root", file=inv.source))
            for key in ANSIBLE_PASSWORD_KEYS:
                value = (gvars_.get(key) or "").strip()
                if value and not value.startswith("{{"):
                    out.append(_finding("inv-plaintext-password", f"{group}:vars `{key}` 평문", file=inv.source))
    for rel, mapping in project.var_files:
        for key, node in mapping.items():
            if key.lower().startswith(("ansible_ssh_common_args", "ansible_ssh_args")):
                if any(INSECURE_SSH_RE.search(t) for t in _scalar_texts(node)):
                    out.append(_finding("cfg-ssh-args-insecure", f"{key}", file=rel))
    return out


# ===================================================================== sensitive
_SENSITIVE_COMPILED = [(key, rule, ko, re.compile(pattern, re.IGNORECASE))
                       for key, rule, ko, pattern in C.SENSITIVE_AREAS]


def _task_haystack(task: M.Task) -> str:
    bits: list[str] = [task.name or "", task.module or "", task.cmd_text()]
    for key, node in task.args.items():
        bits.append(key)
        bits.extend(_scalar_texts(node))
    return " \n ".join(b for b in bits if b)


def audit_sensitive(project: M.Project) -> list[Finding]:
    out: list[Finding] = []
    for task in _all_tasks(project):
        hay = _task_haystack(task)
        for key, rule_id, ko, regex in _SENSITIVE_COMPILED:
            if regex.search(hay):
                out.append(_tfind(rule_id, f"{ko} — {task.name or task.module}", task))
    return out


# ===================================================================== 전체
def audit_project(project: M.Project) -> AuditResult:
    findings: list[Finding] = []
    findings += audit_parse(project)
    findings += audit_yaml11(project)
    findings += audit_play(project)
    findings += audit_become(project)
    findings += audit_task(project)
    findings += audit_module(project)
    findings += audit_idempotency(project)
    findings += audit_secret(project)
    findings += audit_handler(project)
    findings += audit_dependency(project)
    findings += audit_config(project)
    findings += audit_sensitive(project)

    counts = {BLOCK: 0, WARN: 0, NOTE: 0, HOLD: 0}
    area_counts: dict[str, int] = {a: 0 for a in AREA_ORDER}
    for f in findings:
        counts[f.severity] = counts.get(f.severity, 0) + 1
        area = RULES[f.rule].area
        area_counts[area] = area_counts.get(area, 0) + 1
    score = max(0, 100 - PENALTY[BLOCK] * counts[BLOCK] - PENALTY[WARN] * counts[WARN])
    if counts[BLOCK] or counts[HOLD]:
        verdict = "hold"
    elif counts[WARN]:
        verdict = "warn"
    else:
        verdict = "pass"
    ordered = sorted(findings, key=lambda f: (SEVERITY_ORDER.get(f.severity, 9), f.rule, f.file or "", f.line or 0))
    return AuditResult(findings=ordered, score=score, verdict=verdict, counts=counts,
                       area_counts=area_counts)


def compare_audits(before: AuditResult, after: AuditResult) -> dict:
    b_hit = {f.rule for f in before.findings}
    a_hit = {f.rule for f in after.findings}
    return {
        "before_score": before.score, "after_score": after.score,
        "before_verdict": before.verdict_ko(), "after_verdict": after.verdict_ko(),
        "before_counts": dict(before.counts), "after_counts": dict(after.counts),
        "resolved": sorted(b_hit - a_hit), "new": sorted(a_hit - b_hit),
        "remaining": sorted(a_hit),
    }


# ===================================================================== 보고용 요약
def sensitivity_report(project: M.Project) -> dict:
    rows: dict[str, list[M.Task]] = {key: [] for key, _, _, _ in C.SENSITIVE_AREAS}
    ko_map = {key: ko for key, _, ko, _ in C.SENSITIVE_AREAS}
    rule_map = {key: rule for key, rule, _, _ in C.SENSITIVE_AREAS}
    for task in _all_tasks(project):
        hay = _task_haystack(task)
        for key, rule_id, ko, regex in _SENSITIVE_COMPILED:
            if regex.search(hay) and task not in rows[key]:
                rows[key].append(task)
    total = sum(len(v) for v in rows.values())
    return {"area_ko": ko_map, "rule_ids": rule_map, "rows": rows, "total": total,
            "by_area": {k: {"ko": ko_map[k], "count": len(v)} for k, v in rows.items()}}


def verification_plan(project: M.Project) -> dict:
    """저장소가 실제로 가진 도구를 찾아 '검증 루프'를 만든다 — 이 도구는 실행하지 않는다."""
    rels = [f.rel for f in project.files]
    signs: dict[str, bool] = {}
    for tool, markers in C.REPO_TOOL_SIGNS.items():
        hit = False
        for marker in markers:
            if marker.endswith("/"):
                hit = hit or any(r.startswith(marker) for r in rels)
            else:
                hit = hit or any(r == marker or r.endswith("/" + marker) for r in rels)
        signs[tool] = hit
    has_dir_molecule = any("molecule" in r.split("/") for r in rels)
    signs["molecule"] = signs["molecule"] or has_dir_molecule
    playbooks = [f.rel for f in project.playbooks()]
    inventory = project.inventory.source if project.inventory is not None else None
    target = playbooks[0] if playbooks else "site.yml"
    inv_flag = f"-i {inventory}" if inventory else "-i inventory"
    steps: list[dict] = [
        {"step": 1, "cmd": f"ansible-playbook --syntax-check {inv_flag} {target}",
         "why": "문법·구조·include·역할 참조 확인 (실행하지 않음)", "source": "ansible-core"},
        {"step": 2, "cmd": "ansible-lint", "why": "저장소 규칙·모듈 인자·관례 검사",
         "source": "repo" if signs["ansible-lint"] else "별도 설치"},
        {"step": 3, "cmd": f"ansible-playbook --check --diff --limit <한 대> {inv_flag} {target}",
         "why": "드라이런 — 무엇이 바뀔지 먼저 본다 (check_mode: false 태스크는 실제로 돈다)", "source": "ansible-core"},
        {"step": 4, "cmd": f"ansible-playbook --limit <한 대> {inv_flag} {target}",
         "why": "카나리 한 대에만 적용 · 다른 세션·콘솔을 유지", "source": "skill"},
        {"step": 5, "cmd": f"ansible-playbook --limit <한 대> {inv_flag} {target}",
         "why": "두 번째 실행은 changed=0 이어야 한다 — 멱등성 확인", "source": "skill"},
        {"step": 6, "cmd": "ss -ltn / systemctl status <서비스> / journalctl -u <서비스> -n 50",
         "why": "서비스·포트·로그를 실제로 확인 — 바뀌었다고 말하지 않는다", "source": "skill"},
    ]
    if signs["molecule"]:
        steps.insert(2, {"step": 0, "cmd": "molecule test", "why": "저장소의 molecule 시나리오",
                         "source": "repo"})
    if signs["tox"]:
        steps.insert(2, {"step": 0, "cmd": "tox", "why": "저장소의 tox 매트릭스", "source": "repo"})
    if signs["make"]:
        steps.insert(2, {"step": 0, "cmd": "make test (Makefile 타깃 확인)", "why": "저장소의 make 루프",
                         "source": "repo"})
    for i, step in enumerate(steps, start=1):
        step["step"] = i
    sens = sensitivity_report(project)
    return {"tools": signs, "steps": steps, "sensitive_total": sens["total"],
            "sensitive_by_area": sens["by_area"], "playbook": target, "inventory": inventory,
            "note": "이 도구는 아무것도 실행하지 않습니다 — 위 명령은 저장소에서 직접 돌려 결과를 확인하세요."}
