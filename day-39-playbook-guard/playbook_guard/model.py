"""플레이북 묶음 모델 — 파일을 종류별로 읽고, 플레이·역할·태스크로 펼치고, 상속을 계산한다.

실행하지 않는다. YAML 을 읽고, include/import/roles 를 이 묶음 안에서 풀어 보고,
become·when·tags·no_log 같은 지시어가 play → block → task 순서로 어떻게 상속됐는지 계산한다.
묶음 밖(동적 include·외부 역할·설치된 컬렉션)은 풀지 않고 '확인하지 못함'으로 남긴다.
"""

from __future__ import annotations

import configparser
import posixpath
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from . import catalog as C
from . import yaml11 as Y

KIND_PLAYBOOK = "playbook"
KIND_TASKS = "tasks"
KIND_HANDLERS = "handlers"
KIND_DEFAULTS = "defaults"
KIND_VARS = "vars"
KIND_META = "meta"
KIND_ARGUMENT_SPECS = "argument_specs"
KIND_REQUIREMENTS = "requirements"
KIND_CONFIG = "config"
KIND_INVENTORY = "inventory"
KIND_OTHER = "other"

PLAY_ONLY_KEYS = frozenset({"hosts", "tasks", "roles", "pre_tasks", "post_tasks", "handlers",
                            "gather_facts", "serial", "strategy", "vars_prompt", "vars_files",
                            "import_playbook", "max_fail_percentage", "order", "force_handlers",
                            "any_errors_fatal", "remote_user", "gather_subset"})

KIND_KO = {
    KIND_PLAYBOOK: "플레이북", KIND_TASKS: "태스크 파일", KIND_HANDLERS: "핸들러 파일",
    KIND_DEFAULTS: "역할 기본값", KIND_VARS: "변수", KIND_META: "역할 메타",
    KIND_ARGUMENT_SPECS: "역할 인자 스펙", KIND_REQUIREMENTS: "요구사항", KIND_CONFIG: "ansible.cfg",
    KIND_INVENTORY: "인벤토리", KIND_OTHER: "기타",
}

TASK_SOURCES_KO = {"play": "tasks", "pre": "pre_tasks", "post": "post_tasks", "handler": "handlers"}

INCLUDE_TASK_MODULES = frozenset({"include_tasks", "import_tasks"})
INCLUDE_ROLE_MODULES = frozenset({"include_role", "import_role"})
IMPORT_PLAYBOOK_MODULES = frozenset({"import_playbook"})

# 태스크 키워드 밖에서 모듈이 아닌 것들 (플레이 항목에서만)
NON_MODULE_KEYS = C.TASK_KEYWORDS | C.WITH_KEYWORDS

MAX_FILES = 4000
MAX_FILE_BYTES = 2_000_000


# ===================================================================== 노드 도우미
def _txt(node: Y.Node | None) -> str | None:
    if node is None:
        return None
    value = Y.text_of(node)
    return value.strip() if isinstance(value, str) else value


def _bool(node: Y.Node | None) -> bool | None:
    return Y.bool_of(node)


def _text_list(node: Y.Node | None) -> list[str]:
    out: list[str] = []
    for item in Y.sequence_items(node):
        if item.kind == "scalar" and item.value is not None:
            out.append(Y.text_of(item) or "")
    return out


def _map_items(node: Y.Node | None) -> dict[str, Y.Node]:
    if node is None or node.kind != "map":
        return {}
    return {name: value for name, _, value in node.pairs}


def norm_rel(rel: str) -> str:
    rel = rel.replace("\\", "/")
    while rel.startswith("./"):
        rel = rel[2:]
    stripped = posixpath.normpath(rel)
    return "" if stripped == "." else stripped


def join_rel(base_rel: str, target: str) -> str:
    """base_rel 파일 기준 상대 경로를 묶음 안 상대 경로로."""
    folder = posixpath.dirname(base_rel)
    combined = posixpath.normpath(posixpath.join(folder, target.replace("\\", "/")))
    while combined.startswith("./"):
        combined = combined[2:]
    return combined


# ===================================================================== 로딩 자료
@dataclass
class LoadedFile:
    rel: str
    kind: str
    text: str
    doc: Y.Document | None = None
    ini: dict[str, dict[str, str]] | None = None
    inventory: "Inventory | None" = None
    parse_error: str | None = None

    def label(self) -> str:
        return self.rel


@dataclass
class RoleRef:
    role: str
    line: int
    become: bool | None = None
    become_user: str | None = None
    become_method: str | None = None
    tags: list[str] = field(default_factory=list)
    when: list[Y.Node] = field(default_factory=list)
    vars: dict[str, Y.Node] = field(default_factory=dict)
    dynamic: bool = False
    from_task: bool = False


@dataclass
class Role:
    name: str
    base: str
    files: dict[str, LoadedFile] = field(default_factory=dict)   # kind → file

    def get(self, kind: str) -> LoadedFile | None:
        return self.files.get(kind)


class TextNode:
    """자유 형식(free-form) 인자에서 뽑은 문자열 값 — YAML 스칼라 노드처럼 읽힌다."""
    kind = "scalar"
    style = None
    tag = Y.TAG + "str"
    is_bool = False
    is_int = False
    is_float = False
    is_null = False
    is_str = True

    def __init__(self, value: str, line: int):
        self.value = value
        self.raw = value
        self.line = line
        self.end_line = line
        self.col = 1

    def scalars(self):
        yield self


CMD_FREE_KV = frozenset({"creates", "removes", "chdir", "executable", "warn", "stdin",
                         "stdin_add_newline", "strip_empty_ends", "cmd"})
CMD_FAMILY_SHORT = frozenset({"command", "shell", "raw", "script"})


def _shlex_tokens(text: str) -> list[str]:
    import shlex
    try:
        return shlex.split(text, posix=True)
    except ValueError:
        return text.split()


def _parse_kv_args(text: str) -> dict[str, str]:
    """`src=a dest=/b mode=0644` 같은 자유 형식 인자 → dict (값은 문자열)."""
    out: dict[str, str] = {}
    for token in _shlex_tokens(text):
        if "=" not in token:
            continue
        key, _, value = token.partition("=")
        if key and key.replace("_", "").isalnum():
            out[key] = value
    return out


def split_command_freeform(text: str) -> tuple[str, dict[str, str]]:
    """command·shell 자유 형식에서 `creates=… chdir=…` 같은 인자를 떼고 명령 문자열만 남긴다."""
    cmd_parts: list[str] = []
    kv: dict[str, str] = {}
    for token in _shlex_tokens(text):
        if "=" in token and token.split("=", 1)[0] in CMD_FREE_KV:
            key, _, value = token.partition("=")
            kv[key] = value
        else:
            cmd_parts.append(token)
    return " ".join(cmd_parts), kv


@dataclass
class Task:
    file: str
    line: int
    node: Y.Node | None
    name: str | None
    module: str | None
    module_resolved: C.ModuleInfo | None
    module_value: Y.Node | None
    args: dict[str, Y.Node] = field(default_factory=dict)
    args_node: Y.Node | None = None
    free_form: str | None = None
    free_form_node: Y.Node | None = None
    source: str = "play"
    role: str | None = None
    play: "Play | None" = None
    is_handler: bool = False
    # 직접 쓴 값
    become: bool | None = None
    become_user: str | None = None
    become_method: str | None = None
    become_flags: str | None = None
    tags: list[str] = field(default_factory=list)
    when: list[Y.Node] = field(default_factory=list)
    ignore_errors: bool | None = None
    ignore_unreachable: bool | None = None
    failed_when: Y.Node | None = None
    changed_when: Y.Node | None = None
    check_mode: bool | None = None
    no_log: bool | None = None
    delegate_to: str | None = None
    run_once: bool | None = None
    until: Y.Node | None = None
    retries: Y.Node | None = None
    delay: Y.Node | None = None
    register: str | None = None
    notify: list[tuple[str, int]] = field(default_factory=list)
    notify_dynamic: list[tuple[str, int]] = field(default_factory=list)
    loop_node: Y.Node | None = None
    with_keyword: str | None = None
    environment: list[Y.Node] = field(default_factory=list)
    vars: dict[str, Y.Node] = field(default_factory=dict)
    async_node: Y.Node | None = None
    poll_node: Y.Node | None = None
    listen: list[str] = field(default_factory=list)
    action_key_used: bool = False
    local_action_used: bool = False
    meta_value: str | None = None
    # 유효값
    eff_become: bool = False
    eff_become_user: str | None = None
    eff_become_method: str | None = None
    eff_tags: list[str] = field(default_factory=list)
    eff_when: list[Y.Node] = field(default_factory=list)
    eff_ignore_errors: bool = False
    eff_check_mode: bool = False
    eff_no_log: bool = False
    eff_delegate_to: str | None = None
    eff_environment: list[Y.Node] = field(default_factory=list)
    eff_vars: dict[str, Y.Node] = field(default_factory=dict)
    become_from: str | None = None
    eff_notify: list[tuple[str, int]] = field(default_factory=list)

    # ---- 편의 ----
    @property
    def short(self) -> str | None:
        return self.module_resolved.short if self.module_resolved else None

    @property
    def fqcn(self) -> str | None:
        if self.module_resolved and self.module_resolved.fqcn:
            return self.module_resolved.fqcn
        return None

    def arg(self, key: str) -> Y.Node | None:
        return self.args.get(key)

    def arg_text(self, key: str) -> str | None:
        return _txt(self.args.get(key))

    def arg_bool(self, key: str) -> bool | None:
        return _bool(self.args.get(key))

    def cmd_text(self) -> str:
        """command·shell 의 실행 문자열 — free-form 또는 `cmd:`."""
        if self.free_form:
            return self.free_form
        cmd = self.arg("cmd")
        if cmd is not None and cmd.kind == "scalar" and cmd.value is not None:
            return Y.text_of(cmd) or ""
        argv = self.arg("argv")
        if argv is not None and argv.kind == "seq":
            return " ".join(Y.text_of(x) or "" for x in argv.items)
        return ""

    def location(self) -> str:
        return f"{self.file}:{self.line}"


@dataclass
class Play:
    file: str
    line: int
    node: Y.Node | None
    name: str | None
    hosts: str | None
    become: bool | None = None
    become_user: str | None = None
    become_method: str | None = None
    remote_user: str | None = None
    connection: str | None = None
    gather_facts: bool | None = None
    serial: str | None = None
    strategy: str | None = None
    max_fail_percentage: str | None = None
    tags: list[str] = field(default_factory=list)
    vars: dict[str, Y.Node] = field(default_factory=dict)
    effective_vars: dict[str, Y.Node] = field(default_factory=dict)
    vars_files: list[tuple[str, int]] = field(default_factory=list)
    vars_prompt: list[Y.Node] = field(default_factory=list)
    environment: list[Y.Node] = field(default_factory=list)
    roles: list[RoleRef] = field(default_factory=list)
    handlers: list[Task] = field(default_factory=list)
    tasks: list[Task] = field(default_factory=list)
    unknown_keys: list[tuple[str, int]] = field(default_factory=list)
    missing_hosts: bool = False
    empty: bool = False
    import_playbook: str | None = None
    import_line: int | None = None
    missing_files: list[tuple[str, int, str]] = field(default_factory=list)
    dynamic_refs: list[tuple[str, int, str]] = field(default_factory=list)
    unresolved_roles: list[tuple[str, int, str]] = field(default_factory=list)


@dataclass
class Inventory:
    groups: dict[str, set[str]] = field(default_factory=dict)
    children: dict[str, set[str]] = field(default_factory=dict)
    host_vars: dict[str, dict[str, str]] = field(default_factory=dict)
    group_vars: dict[str, dict[str, str]] = field(default_factory=dict)
    source: str | None = None

    def all_hosts(self) -> set[str]:
        return set(self.host_vars) | {h for members in self.groups.values() for h in members}

    def _resolve(self, name: str, stack: frozenset[str] = frozenset()) -> set[str]:
        if name in stack:
            return set()
        out = set(self.groups.get(name, set()))
        for child in self.children.get(name, set()):
            out |= self._resolve(child, stack | {name})
        return out

    def match(self, pattern: str) -> set[str]:
        """Ansible 패턴의 흔한 형태 — `all`·`*`·그룹·`a:b`·`!제외`·호스트 이름."""
        pattern = (pattern or "").strip()
        if not pattern:
            return set()
        if pattern in ("all", "*"):
            return self.all_hosts()
        selected: set[str] = set()
        excluded: set[str] = set()
        hosts = self.all_hosts()
        for raw in re.split(r"[:,]", pattern):
            part = raw.strip()
            if not part:
                continue
            negate = part.startswith("!")
            if negate:
                part = part[1:]
            part = re.sub(r"\[[^\]]*\]$", "", part).strip()
            if part in ("all", "*"):
                hit = set(hosts)
            elif part in self.groups or part in self.children:
                hit = self._resolve(part)
            elif part in hosts:
                hit = {part}
            elif any(ch in part for ch in "*?["):
                hit = {h for h in hosts if _glob_match(part, h)}
            else:
                hit = set()
            if negate:
                excluded |= hit
            else:
                selected |= hit
        return selected - excluded


def _glob_match(pattern: str, name: str) -> bool:
    regex = "^" + re.escape(pattern).replace(r"\*", ".*").replace(r"\?", ".") + "$"
    return re.match(regex, name) is not None


@dataclass
class Project:
    root: Path | None = None
    files: list[LoadedFile] = field(default_factory=list)
    by_rel: dict[str, LoadedFile] = field(default_factory=dict)
    plays: list[Play] = field(default_factory=list)
    roles: dict[str, Role] = field(default_factory=dict)
    config: dict[str, dict[str, str]] | None = None
    config_file: LoadedFile | None = None
    inventory: Inventory | None = None
    inventory_files: list[LoadedFile] = field(default_factory=list)
    inventories: list[Inventory] = field(default_factory=list)
    requirements: LoadedFile | None = None
    load_issues: list[tuple[str, Y.Issue]] = field(default_factory=list)   # (file, issue)
    var_files: list[tuple[str, dict[str, Y.Node]]] = field(default_factory=list)
    missing_refs: list[tuple[str, int, str, str]] = field(default_factory=list)   # file,line,kind,target
    dynamic_refs: list[tuple[str, int, str]] = field(default_factory=list)
    unresolved_roles: list[tuple[str, int, str]] = field(default_factory=list)
    _role_stack: list[str] = field(default_factory=list)

    # ---- 종류별 접근 ----
    def of_kind(self, kind: str) -> list[LoadedFile]:
        return [f for f in self.files if f.kind == kind]

    def playbooks(self) -> list[LoadedFile]:
        return self.of_kind(KIND_PLAYBOOK)

    def has_anything(self) -> bool:
        return bool(self.files)

    def all_tasks(self) -> list[Task]:
        out: list[Task] = []
        for play in self.plays:
            out.extend(play.tasks)
        return out

    def all_handlers(self) -> list[Task]:
        out: list[Task] = []
        for play in self.plays:
            out.extend(play.handlers)
        return out

    def match_hosts(self, pattern: str) -> set[str]:
        """읽은 인벤토리 전부를 합쳐 패턴에 맞는 호스트. 하나도 못 찾으면 빈 집합."""
        out: set[str] = set()
        for inv in self.inventories:
            out |= inv.match(pattern)
        return out

    def summary(self) -> str:
        kinds: dict[str, int] = {}
        for f in self.files:
            kinds[f.kind] = kinds.get(f.kind, 0) + 1
        bits = [f"{KIND_KO.get(k, k)} {v}" for k, v in sorted(kinds.items(), key=lambda kv: KIND_KO.get(kv[0], kv[0]))]
        n_tasks = len(self.all_tasks())
        n_handlers = len(self.all_handlers())
        return (f"묶음: 파일 {len(self.files)}개 ({' · '.join(bits) or '없음'}) · 역할 {len(self.roles)}개 · "
                f"플레이 {len(self.plays)}개 · 태스크 {n_tasks}개 · 핸들러 {n_handlers}개")


# ===================================================================== 읽기
def _parse_cfg(text: str) -> dict[str, dict[str, str]] | None:
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str          # type: ignore[assignment]
    try:
        parser.read_string(text)
    except configparser.Error:
        return None
    out: dict[str, dict[str, str]] = {}
    for section in parser.sections():
        out[section.strip().lower()] = {k.strip().lower(): v.strip() for k, v in parser.items(section)}
    if not out and parser.defaults():
        out["defaults"] = {k.strip().lower(): v.strip() for k, v in parser.defaults().items()}
    return out


_INI_SECTION = re.compile(r"^\s*\[([^\]]+)\]\s*$")


def _parse_ini_inventory(text: str, source: str) -> Inventory | None:
    inv = Inventory(source=source)
    section: str | None = None
    kind = "hosts"
    saw_section = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        match = _INI_SECTION.match(line)
        if match:
            saw_section = True
            name = match.group(1).strip()
            if ":" in name:
                group, _, suffix = name.partition(":")
                section = group.strip()
                kind = suffix.strip().lower()
            else:
                section = name
                kind = "hosts"
            if kind == "children":
                inv.children.setdefault(section, set())
            elif kind == "vars":
                inv.group_vars.setdefault(section, {})
            else:
                inv.groups.setdefault(section, set())
            continue
        if not saw_section:
            return None
        if kind == "vars":
            key, _, value = line.partition("=")
            inv.group_vars.setdefault(section or "", {})[key.strip().lower()] = value.strip()
        elif kind == "children":
            inv.children.setdefault(section or "", set()).add(line.split()[0])
        else:
            tokens = line.split()
            host = tokens[0]
            inv.groups.setdefault(section or "", set()).add(host)
            for token in tokens[1:]:
                key, sep, value = token.partition("=")
                if sep:
                    inv.host_vars.setdefault(host, {})[key.strip().lower()] = value.strip()
    return inv if saw_section else None


def _parse_yaml_inventory(doc: Y.Document, source: str) -> Inventory | None:
    inv = Inventory(source=source)
    if doc.root is None or doc.root.kind != "map":
        return None
    if not any(name in ("all", "ungrouped") for name in doc.root.keys()):
        return None

    def walk(group: str, node: Y.Node, depth: int = 0) -> None:
        if depth > 8 or node.kind != "map":
            return
        inv.groups.setdefault(group, set())
        hosts = _map_items(node.key_node("hosts"))
        for host, hvars in hosts.items():
            inv.groups[group].add(host)
            if hvars.kind == "map":
                inv.host_vars[host] = {k: (Y.text_of(v) or "") for k, v in _map_items(hvars).items()}
        gvars = _map_items(node.key_node("vars"))
        if gvars:
            inv.group_vars[group] = {k: (Y.text_of(v) or "") for k, v in gvars.items()}
        children = _map_items(node.key_node("children"))
        for child_name, child_node in children.items():
            inv.children.setdefault(group, set()).add(child_name)
            walk(child_name, child_node, depth + 1)

    all_node = doc.root.key_node("all")
    if all_node is not None and all_node.kind == "map":
        walk("all", all_node)
        ungrouped = doc.root.key_node("ungrouped")
        if ungrouped is not None and ungrouped.kind == "map":
            walk("ungrouped", ungrouped)
            inv.children.setdefault("all", set()).add("ungrouped")
    else:
        for name in doc.root.keys():
            node = doc.root.key_node(name)
            if node is not None and node.kind == "map":
                walk(name, node)
    return inv if inv.groups else None


NON_ANSIBLE_PARTS = frozenset({".github", ".gitlab", "manifests", "charts", "helm", "gitlab-ci",
                               "terraform", "packer", ".devcontainer", "node_modules"})
NON_ANSIBLE_NAMES = frozenset({"galaxy.yml", "galaxy.yaml", "molecule.yml", ".pre-commit-config.yaml",
                               "docker-compose.yml", "docker-compose.yaml", "compose.yml",
                               "compose.yaml", "kustomization.yml", "kustomization.yaml"})


def classify(rel: str, text: str, doc: Y.Document | None) -> str:
    base = posixpath.basename(rel.lower())
    parts = rel.lower().split("/")
    if any(part in NON_ANSIBLE_PARTS for part in parts[:-1]) or base in NON_ANSIBLE_NAMES:
        return KIND_OTHER
    if parts and parts[-1].endswith(("docker-compose.yml", "docker-compose.yaml")):
        return KIND_OTHER
    if base == "ansible.cfg" or base.endswith(".cfg"):
        return KIND_CONFIG
    if base in ("requirements.yml", "requirements.yaml"):
        return KIND_REQUIREMENTS
    if "roles" in parts:
        idx = parts.index("roles")
        rest = parts[idx + 2:]
        if rest[:2] == ["meta", "main.yml"] or rest[:2] == ["meta", "main.yaml"]:
            return KIND_META
        if base in ("argument_specs.yml", "argument_specs.yaml"):
            return KIND_ARGUMENT_SPECS
        if rest and rest[0] == "defaults":
            return KIND_DEFAULTS
        if rest and rest[0] == "vars":
            return KIND_VARS
        if rest and rest[0] == "handlers":
            return KIND_HANDLERS
        if rest and rest[0] == "tasks":
            return KIND_TASKS
        return KIND_OTHER
    if "group_vars" in parts or "host_vars" in parts:
        return KIND_VARS
    if base in ("hosts", "hosts.ini", "inventory.ini", "inventory"):
        return KIND_INVENTORY
    if "inventory" in parts:
        return KIND_INVENTORY
    if doc is None or doc.root is None:
        return KIND_OTHER
    root = doc.root
    if root.kind == "seq" and root.items:
        first_maps = [item for item in root.items if item.kind == "map"]
        if any(item.has("hosts") or item.has("import_playbook") or
               item.has("ansible.builtin.import_playbook") for item in first_maps):
            return KIND_PLAYBOOK
        if any(item.keys() and any(k in PLAY_ONLY_KEYS for k in item.keys()) for item in first_maps):
            return KIND_PLAYBOOK
        if first_maps:
            return KIND_TASKS
    if root.kind == "map":
        all_node = root.key_node("all")
        if all_node is not None and all_node.kind == "map" and any(
                all_node.has(k) for k in ("children", "hosts", "vars")):
            return KIND_INVENTORY
        keys = set(root.keys())
        if keys & PLAY_ONLY_KEYS:
            return KIND_PLAYBOOK
        if "name" in keys and any(k not in NON_MODULE_KEYS for k in keys):
            return KIND_TASKS
    return KIND_OTHER


def _looks_like_ini(text: str) -> bool:
    """첫 비주석·비빈 줄이 `[섹션]` 이면 INI 인벤토리."""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        return bool(_INI_SECTION.match(line))
    return False


def _load_one(rel: str, text: str) -> LoadedFile:
    rel = norm_rel(rel)
    base = posixpath.basename(rel.lower())
    if len(text) > MAX_FILE_BYTES:
        lf = LoadedFile(rel=rel, kind=KIND_OTHER, text=text, parse_error="파일이 너무 큽니다")
        return lf
    if base == "ansible.cfg" or base.endswith(".cfg"):
        cfg = _parse_cfg(text)
        return LoadedFile(rel=rel, kind=KIND_CONFIG, text=text, ini=cfg,
                          parse_error=None if cfg is not None else "ini 를 읽지 못했습니다")
    looks_ini = _looks_like_ini(text) or base.endswith(".ini")
    is_inventory_name = (base in ("hosts", "hosts.ini", "inventory.ini", "inventory") or
                         "inventory" in rel.lower().split("/") or base.endswith(".ini"))
    if is_inventory_name and looks_ini:
        inv = _parse_ini_inventory(text, rel)
        if inv is not None:
            return LoadedFile(rel=rel, kind=KIND_INVENTORY, text=text, inventory=inv)
    doc = Y.compose(text)
    kind = classify(rel, text, doc)
    lf = LoadedFile(rel=rel, kind=kind, text=text, doc=doc)
    if kind == KIND_INVENTORY:
        if looks_ini:
            inv = _parse_ini_inventory(text, rel)
            if inv is not None:
                lf.inventory = inv
                return lf
        inv = _parse_yaml_inventory(doc, rel)
        if inv is not None:
            lf.inventory = inv
        else:
            lf.parse_error = "인벤토리로 읽지 못했습니다"
    return lf


def add_text(project: Project, text: str, name: str = "site.yml") -> LoadedFile:
    """텍스트 하나를 묶음에 더한다. 이름으로 종류를 정하고, 모르면 내용으로 정한다."""
    lf = _load_one(name, text)
    existing = project.by_rel.get(lf.rel)
    if existing is not None:
        project.files = [f for f in project.files if f.rel != lf.rel]
    project.files.append(lf)
    project.by_rel[lf.rel] = lf
    if lf.doc is not None:
        for issue in lf.doc.issues:
            project.load_issues.append((lf.rel, issue))
    if lf.kind == KIND_CONFIG:
        project.config = lf.ini
        project.config_file = lf
    elif lf.kind == KIND_INVENTORY:
        project.inventory_files.append(lf)
        if lf.inventory is not None:
            project.inventories.append(lf.inventory)
            if project.inventory is None:
                project.inventory = lf.inventory
    elif lf.kind == KIND_REQUIREMENTS:
        project.requirements = lf
    return lf


def _role_base(rel: str) -> tuple[str, str] | None:
    parts = rel.split("/")
    if "roles" not in parts:
        return None
    idx = parts.index("roles")
    if idx + 1 >= len(parts):
        return None
    name = parts[idx + 1]
    base = "/".join(parts[: idx + 2])
    return name, base


ROOT_ROLE_DIRS = {"tasks": KIND_TASKS, "handlers": KIND_HANDLERS, "defaults": KIND_DEFAULTS,
                  "vars": KIND_VARS}


def _rebuild_roles(project: Project) -> None:
    roles: dict[str, Role] = {}
    for f in project.files:
        found = _role_base(f.rel)
        if not found:
            continue
        name, base = found
        role = roles.setdefault(name, Role(name=name, base=base))
        role.files[f.kind] = f
    # 저장소 자체가 역할인 경우 (tasks/main.yml · meta/main.yml 이 맨 위에)
    if project.root is not None and not roles:
        top_names = {f.rel for f in project.files}
        if "tasks/main.yml" in top_names or "tasks/main.yaml" in top_names:
            name = project.root.name
            role = Role(name=name, base=".")
            for f in project.files:
                first, _, rest = f.rel.partition("/")
                if first in ROOT_ROLE_DIRS and rest:
                    f.kind = ROOT_ROLE_DIRS[first]
                    role.files[f.kind] = f
                elif f.rel in ("meta/main.yml", "meta/main.yaml"):
                    f.kind = KIND_META
                    role.files[f.kind] = f
                elif f.rel in ("meta/argument_specs.yml", "meta/argument_specs.yaml"):
                    f.kind = KIND_ARGUMENT_SPECS
                    role.files[f.kind] = f
            roles[name] = role
        elif "meta/main.yml" in top_names:
            role = roles.setdefault(project.root.name, Role(name=project.root.name, base="."))
            for f in project.files:
                if f.rel in ("meta/main.yml", "meta/main.yaml"):
                    f.kind = KIND_META
                    role.files[f.kind] = f
    project.roles = roles


def load_project_dir(project: Project, root: Path, exclude: Iterable[str] = ()) -> None:
    """폴더 하나를 읽는다 — .git·가상환경·캐시·다른 프로젝트 뿌리(exclude)는 건너뛴다. 실행·설치는 하지 않는다."""
    root = root.expanduser().resolve()
    project.root = root
    skip = {".git", ".tox", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache",
            ".molecule", ".cache", "work"}
    excluded = tuple(M_EX for M_EX in (norm_rel(str(e)) for e in exclude) if M_EX)
    count = 0
    for path in sorted(root.rglob("*")):
        if count >= MAX_FILES:
            break
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if any(part in skip for part in rel.split("/")):
            continue
        if excluded and any(rel == ex or rel.startswith(ex + "/") for ex in excluded):
            continue
        parts_low = rel.lower().split("/")
        in_var_dir = any(p in ("group_vars", "host_vars") for p in parts_low[:-1])
        if path.suffix.lower() not in (".yml", ".yaml", ".cfg", ".ini") \
                and path.name not in ("hosts", "inventory", "ansible.cfg") and not in_var_dir:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        add_text(project, text, rel)
        count += 1
    _rebuild_roles(project)


def _lookup_file(project: Project, base_rel: str, target: str) -> LoadedFile | None:
    """include·vars_files 대상 찾기 — 원문 그대로, 없으면 .yml/.yaml/.json 확장자를 붙여 본다."""
    joined = join_rel(base_rel, target)
    for candidate in (joined, joined + ".yml", joined + ".yaml", joined + ".json"):
        found = project.by_rel.get(candidate)
        if found is not None:
            return found
    return None


def _role_for(project: Project, name: str) -> Role | None:
    base_name = name.rpartition(".")[2]
    role = project.roles.get(name) or project.roles.get(base_name)
    if role is not None:
        return role
    folder_hint = name.replace(".", "/")
    for flag, r in project.roles.items():
        if r.base.endswith(folder_hint) or r.base.endswith(name):
            return r
    return None


def build_plays(project: Project, only_playbooks: Iterable[str] | None = None) -> None:
    """플레이북 파일을 플레이·태스크로 펼친다. 여러 번 불러도 처음부터 다시 만든다.
    only_playbooks 를 주면 그 파일들에서만 플레이를 만든다 (참조 해석용 파일은 그대로 읽힌다)."""
    project.plays = []
    project.missing_refs = []
    project.dynamic_refs = []
    project.unresolved_roles = []
    project.var_files = []
    seen_playbooks: set[str] = set()
    only = None if only_playbooks is None else {norm_rel(p) for p in only_playbooks}
    for lf in project.playbooks():
        if only is not None and lf.rel not in only:
            continue
        _build_playbook(project, lf, seen_playbooks, depth=0)
    # 변수 파일 (group_vars·host_vars·role defaults/vars)
    for lf in project.files:
        if lf.kind in (KIND_VARS, KIND_DEFAULTS) and lf.doc is not None and lf.doc.root is not None:
            if lf.doc.root.kind == "map":
                project.var_files.append((lf.rel, _map_items(lf.doc.root)))


def _build_playbook(project: Project, lf: LoadedFile, seen: set[str], depth: int) -> None:
    if depth > 8 or lf.rel in seen or lf.doc is None:
        return
    seen.add(lf.rel)
    doc = lf.doc
    if doc.root is None:
        return
    if doc.root.kind != "seq":
        if not doc.ok():
            return
        return
    for item in doc.root.items:
        if item.kind != "map":
            continue
        imp = item.key_node("import_playbook") or item.key_node("ansible.builtin.import_playbook")
        if imp is not None:
            target = _txt(imp)
            play = Play(file=lf.rel, line=item.line, node=item, name=_txt(item.key_node("name")),
                        hosts=None, import_playbook=target, import_line=imp.line)
            project.plays.append(play)
            if target:
                if "{{" in target:
                    project.dynamic_refs.append((lf.rel, imp.line, target))
                    play.dynamic_refs.append((lf.rel, imp.line, target))
                else:
                    child = _lookup_file(project, lf.rel, target)
                    if child is None:
                        project.missing_refs.append((lf.rel, imp.line, "import_playbook", target))
                        play.missing_files.append((lf.rel, imp.line, target))
                    else:
                        _build_playbook(project, child, seen, depth + 1)
            continue
        play = _parse_play(project, lf, item)
        project.plays.append(play)


def _parse_play(project: Project, lf: LoadedFile, item: Y.Node) -> Play:
    keys = _map_items(item)
    unknown = [(k, keys[k].line) for k in keys if k not in C.PLAY_KEYWORDS]
    hosts_node = keys.get("hosts")
    hosts = _txt(hosts_node)
    play = Play(file=lf.rel, line=item.line, node=item, name=_txt(keys.get("name")), hosts=hosts,
                unknown_keys=unknown, missing_hosts=(hosts is None or hosts == ""))
    play.become = _bool(keys.get("become"))
    play.become_user = _txt(keys.get("become_user"))
    play.become_method = _txt(keys.get("become_method"))
    play.remote_user = _txt(keys.get("remote_user"))
    play.connection = _txt(keys.get("connection"))
    play.gather_facts = _bool(keys.get("gather_facts"))
    play.serial = _txt(keys.get("serial"))
    play.strategy = _txt(keys.get("strategy"))
    play.max_fail_percentage = _txt(keys.get("max_fail_percentage"))
    play.tags = _text_list(keys.get("tags"))
    play.vars = _map_items(keys.get("vars"))
    play.environment = Y.sequence_items(keys.get("environment"))
    vf = keys.get("vars_files")
    for entry in Y.sequence_items(vf):
        target = _txt(entry)
        if target is None and entry.kind == "seq":
            for sub in entry.items:
                sub_t = _txt(sub)
                if sub_t:
                    play.vars_files.append((sub_t, sub.line))
        elif target:
            play.vars_files.append((target, entry.line))
    play.vars_prompt = Y.sequence_items(keys.get("vars_prompt"))
    # vars_files 실제 파일 확인
    for target, line in play.vars_files:
        if "{{" in target:
            project.dynamic_refs.append((lf.rel, line, target))
            play.dynamic_refs.append((lf.rel, line, target))
            continue
        found = _lookup_file(project, lf.rel, target)
        if found is None:
            project.missing_refs.append((lf.rel, line, "vars_files", target))
            play.missing_files.append((lf.rel, line, target))
    # 플레이 vars + group_vars/host_vars 상속
    eff_vars: dict[str, Y.Node] = {}
    if project.inventories and hosts:
        matched = project.match_hosts(hosts)
        for inv in project.inventories:
            for gname, gvars_ in inv.group_vars.items():
                eff_vars.update({k: _ScalarTextNode(v) for k, v in gvars_.items()})   # type: ignore[arg-type]
            for host in sorted(matched):
                for k, v in inv.host_vars.get(host, {}).items():
                    eff_vars[k] = _ScalarTextNode(v)      # type: ignore[assignment]
    for rel, mapping in project.var_files:
        if rel.startswith(("group_vars/", "host_vars/")) or "/group_vars/" in rel or "/host_vars/" in rel:
            eff_vars.update(mapping)
    eff_vars.update(play.vars)
    play.effective_vars = eff_vars

    base_ctx = _Context.from_play(play)
    # Ansible 실행 순서: pre_tasks → roles → tasks → post_tasks
    play.tasks.extend(_flatten_nodes(project, lf.rel, Y.sequence_items(keys.get("pre_tasks")),
                                     base_ctx, play, "pre", None, set(), False))
    for entry in Y.sequence_items(keys.get("roles")):
        ref = _parse_role_ref(entry)
        if ref is None:
            continue
        play.roles.append(ref)
        if ref.dynamic:
            project.dynamic_refs.append((lf.rel, ref.line, ref.role))
            play.dynamic_refs.append((lf.rel, ref.line, ref.role))
            continue
        role = _role_for(project, ref.role)
        if role is None:
            project.unresolved_roles.append((lf.rel, ref.line, ref.role))
            play.unresolved_roles.append((lf.rel, ref.line, ref.role))
            continue
        role_tasks, role_handlers = _expand_role(project, role, ref, base_ctx, play, set())
        play.tasks.extend(role_tasks)
        play.handlers.extend(role_handlers)
    for section, source in (("tasks", "play"), ("post_tasks", "post")):
        nodes = Y.sequence_items(keys.get(section))
        play.tasks.extend(_flatten_nodes(project, lf.rel, nodes, base_ctx, play, source, None, set(), False))
    handler_nodes = Y.sequence_items(keys.get("handlers"))
    play.handlers.extend(_flatten_nodes(project, lf.rel, handler_nodes, base_ctx, play, "handler", None, set(), True))

    has_content = bool(play.tasks or play.roles or play.handlers or play.import_playbook)
    play.empty = not has_content
    return play


class _ScalarTextNode:
    """인벤토리 변수(문자열)를 노드 비슷하게 감싼다 — 비밀 규칙이 이름과 값을 같이 본다."""
    kind = "scalar"
    style = None
    line = 0
    end_line = 0
    col = 1
    raw = ""
    tag = Y.TAG + "str"

    def __init__(self, value: str):
        self.value = value
        self.raw = value

    def scalars(self):
        yield self


def _parse_role_ref(entry: Y.Node) -> RoleRef | None:
    if entry.kind == "scalar":
        name = _txt(entry) or ""
        return RoleRef(role=name, line=entry.line, dynamic=("{{" in name))
    if entry.kind != "map":
        return None
    keys = _map_items(entry)
    name = _txt(keys.get("role")) or _txt(keys.get("name")) or ""
    if not name:
        return None
    ref = RoleRef(role=name, line=entry.line, dynamic=("{{" in name))
    ref.become = _bool(keys.get("become"))
    ref.become_user = _txt(keys.get("become_user"))
    ref.become_method = _txt(keys.get("become_method"))
    ref.tags = _text_list(keys.get("tags"))
    ref.when = Y.sequence_items(keys.get("when"))
    ref.vars = _map_items(keys.get("vars"))
    return ref


@dataclass
class _Context:
    become: bool | None = None
    become_user: str | None = None
    become_method: str | None = None
    become_flags: str | None = None
    tags: tuple[str, ...] = ()
    when: tuple[Y.Node, ...] = ()
    ignore_errors: bool | None = None
    check_mode: bool | None = None
    no_log: bool | None = None
    delegate_to: str | None = None
    environment: tuple[Y.Node, ...] = ()
    vars: dict[str, Y.Node] = field(default_factory=dict)
    become_from: str | None = None

    @classmethod
    def from_play(cls, play: Play) -> "_Context":
        return cls(become=play.become, become_user=play.become_user, become_method=play.become_method,
                   tags=tuple(play.tags), environment=tuple(play.environment), vars=dict(play.vars),
                   become_from="play" if play.become is not None else None)

    def merge(self, node: Y.Node | None, *, origin: str = "task") -> "_Context":
        if node is None:
            return _Context(**{**self.__dict__, "vars": dict(self.vars)})
        keys = _map_items(node)
        become = _bool(keys.get("become"))
        new = _Context(**{**self.__dict__, "vars": dict(self.vars)})
        if become is not None:
            new.become = become
            new.become_from = origin
        if "become_user" in keys:
            new.become_user = _txt(keys.get("become_user"))
        if "become_method" in keys:
            new.become_method = _txt(keys.get("become_method"))
        if "become_flags" in keys:
            new.become_flags = _txt(keys.get("become_flags"))
        tags = _text_list(keys.get("tags"))
        if tags:
            new.tags = tuple(self.tags) + tuple(tags)
        when = Y.sequence_items(keys.get("when"))
        if when:
            new.when = tuple(self.when) + tuple(when)
        for flag in ("ignore_errors", "check_mode", "no_log"):
            value = _bool(keys.get(flag))
            if value is not None:
                setattr(new, flag, value)
        if "delegate_to" in keys:
            new.delegate_to = _txt(keys.get("delegate_to"))
        env = Y.sequence_items(keys.get("environment"))
        if env:
            new.environment = tuple(self.environment) + tuple(env)
        new.vars.update(_map_items(keys.get("vars")))
        return new

    def merge_ref(self, ref: RoleRef) -> "_Context":
        new = _Context(**{**self.__dict__, "vars": dict(self.vars)})
        if ref.become is not None:
            new.become = ref.become
            new.become_from = "role"
        if ref.become_user is not None:
            new.become_user = ref.become_user
        if ref.become_method is not None:
            new.become_method = ref.become_method
        if ref.tags:
            new.tags = tuple(self.tags) + tuple(ref.tags)
        if ref.when:
            new.when = tuple(self.when) + tuple(ref.when)
        new.vars.update(ref.vars)
        return new


def _flatten_nodes(project: Project, file_rel: str, nodes: Iterable[Y.Node], ctx: _Context, play: Play,
                   source: str, role: str | None, visited: set[tuple[str, int]], is_handler: bool) -> list[Task]:
    out: list[Task] = []
    for node in nodes:
        if node.kind != "map":
            continue
        key = (file_rel, node.line)
        if key in visited:
            continue
        visited = visited | {key}
        keys = _map_items(node)
        if "block" in keys and not is_handler:
            block_ctx = ctx.merge(node, origin="block")
            for section in ("block", "rescue", "always"):
                sub = Y.sequence_items(keys.get(section))
                out.extend(_flatten_nodes(project, file_rel, sub, block_ctx, play, source, role, visited, False))
            continue
        task = _parse_task(node, file_rel, ctx, play, source, role, is_handler)
        out.append(task)
        # 정적 include/import 는 그 자리에서 펼친다
        short = task.short
        if short in INCLUDE_TASK_MODULES:
            target = task.arg_text("file") or (task.free_form or "").strip()
            out.extend(_expand_include_tasks(project, task, file_rel, target, ctx, play, source, role, visited))
        elif short in INCLUDE_ROLE_MODULES:
            out.extend(_expand_include_role(project, task, file_rel, ctx, play, visited))
    return out


def _expand_include_tasks(project: Project, task: Task, file_rel: str, target: str | None, ctx: _Context,
                          play: Play, source: str, role: str | None,
                          visited: set[tuple[str, int]]) -> list[Task]:
    if not target:
        return []
    if "{{" in target:
        project.dynamic_refs.append((file_rel, task.line, target))
        play.dynamic_refs.append((file_rel, task.line, target))
        return []
    child = _lookup_file(project, file_rel, target)
    if child is None or child.doc is None or child.doc.root is None or child.doc.root.kind != "seq":
        project.missing_refs.append((file_rel, task.line, task.short or "include_tasks", target))
        play.missing_files.append((file_rel, task.line, target))
        return []
    child_rel = child.rel
    new_ctx = ctx.merge(task.node, origin="task") if task.node is not None else ctx
    return _flatten_nodes(project, child_rel, child.doc.root.items, new_ctx, play,
                          f"tasks:{child_rel}", role, visited, False)


def _expand_include_role(project: Project, task: Task, file_rel: str, ctx: _Context, play: Play,
                         visited: set[tuple[str, int]]) -> list[Task]:
    name = task.arg_text("name") or (task.free_form or "").strip()
    if not name:
        return []
    if "{{" in name:
        project.dynamic_refs.append((file_rel, task.line, name))
        play.dynamic_refs.append((file_rel, task.line, name))
        return []
    role = _role_for(project, name)
    if role is None:
        project.unresolved_roles.append((file_rel, task.line, name))
        play.unresolved_roles.append((file_rel, task.line, name))
        return []
    ref = RoleRef(role=name, line=task.line, become=task.become, become_user=task.become_user,
                  become_method=task.become_method, tags=task.tags, when=task.when,
                  vars=task.vars, from_task=True)
    tasks, handlers = _expand_role(project, role, ref, ctx, play, visited)
    play.handlers.extend(handlers)
    return tasks


def _expand_role(project: Project, role: Role, ref: RoleRef, base_ctx: _Context, play: Play,
                 visited: set[tuple[str, int]]) -> tuple[list[Task], list[Task]]:
    if role.name in project._role_stack:
        return [], []
    project._role_stack.append(role.name)
    try:
        return _expand_role_inner(project, role, ref, base_ctx, play, visited)
    finally:
        project._role_stack.pop()


def _expand_role_inner(project: Project, role: Role, ref: RoleRef, base_ctx: _Context, play: Play,
                       visited: set[tuple[str, int]]) -> tuple[list[Task], list[Task]]:
    role_ctx = base_ctx.merge_ref(ref)
    tasks: list[Task] = []
    handlers: list[Task] = []
    # 역할 의존성 (meta/main.yml dependencies) — 로컬 역할이면 먼저 펼친다
    meta = role.get(KIND_META)
    if meta is not None and meta.doc is not None and meta.doc.root is not None:
        deps = Y.sequence_items(Y.plain_map(meta.doc.root).get("dependencies"))
        for dep in deps:
            dep_name = _txt(dep) if dep.kind == "scalar" else (_txt(Y.plain_map(dep).get("role")) or
                                                                _txt(Y.plain_map(dep).get("name")))
            if not dep_name or "{{" in dep_name:
                continue
            dep_role = _role_for(project, dep_name)
            if dep_role is not None:
                dep_tasks, dep_handlers = _expand_role(project, dep_role,
                                                       RoleRef(role=dep_name, line=dep.line),
                                                       base_ctx, play, visited)
                tasks.extend(dep_tasks)
                handlers.extend(dep_handlers)
    tasks_file = role.get(KIND_TASKS)
    if tasks_file is not None and tasks_file.doc is not None and tasks_file.doc.root is not None \
            and tasks_file.doc.root.kind == "seq":
        tasks.extend(_flatten_nodes(project, tasks_file.rel, tasks_file.doc.root.items, role_ctx, play,
                                    f"role:{role.name}", role.name, visited, False))
    handlers_file = role.get(KIND_HANDLERS)
    if handlers_file is not None and handlers_file.doc is not None and handlers_file.doc.root is not None \
            and handlers_file.doc.root.kind == "seq":
        handlers.extend(_flatten_nodes(project, handlers_file.rel, handlers_file.doc.root.items,
                                       role_ctx, play, f"role-handler:{role.name}", role.name,
                                       visited, True))
    return tasks, handlers


def _parse_task(node: Y.Node, file_rel: str, ctx: _Context, play: Play, source: str,
                role: str | None, is_handler: bool) -> Task:
    keys = _map_items(node)
    task = Task(file=file_rel, line=node.line, node=node, name=_txt(keys.get("name")),
                module=None, module_resolved=None, module_value=None, source=source, role=role,
                play=play, is_handler=is_handler)
    # 지시어
    task.become = _bool(keys.get("become"))
    task.become_user = _txt(keys.get("become_user"))
    task.become_method = _txt(keys.get("become_method"))
    task.become_flags = _txt(keys.get("become_flags"))
    task.tags = _text_list(keys.get("tags"))
    task.when = Y.sequence_items(keys.get("when"))
    task.ignore_errors = _bool(keys.get("ignore_errors"))
    task.ignore_unreachable = _bool(keys.get("ignore_unreachable"))
    task.failed_when = keys.get("failed_when")
    task.changed_when = keys.get("changed_when")
    task.check_mode = _bool(keys.get("check_mode"))
    task.no_log = _bool(keys.get("no_log"))
    task.delegate_to = _txt(keys.get("delegate_to"))
    task.run_once = _bool(keys.get("run_once"))
    task.until = keys.get("until")
    task.retries = keys.get("retries")
    task.delay = keys.get("delay")
    task.register = _txt(keys.get("register"))
    task.loop_node = keys.get("loop")
    for with_key in C.WITH_KEYWORDS:
        if with_key in keys:
            task.with_keyword = with_key
            if task.loop_node is None:
                task.loop_node = keys[with_key]
            break
    task.environment = Y.sequence_items(keys.get("environment"))
    task.vars = _map_items(keys.get("vars"))
    task.async_node = keys.get("async")
    task.poll_node = keys.get("poll")
    task.listen = _text_list(keys.get("listen"))
    notify_node = keys.get("notify")
    for entry in Y.sequence_items(notify_node):
        name = _txt(entry)
        if not name:
            continue
        if "{{" in name:
            task.notify_dynamic.append((name, entry.line))
        else:
            task.notify.append((name, entry.line))
    task.eff_notify = list(task.notify)

    # 모듈 키 찾기
    module_keys = [k for k in keys if k not in NON_MODULE_KEYS]
    action_node = keys.get("action")
    local_node = keys.get("local_action")
    if action_node is not None or local_node is not None:
        src_node = action_node if action_node is not None else local_node
        task.action_key_used = action_node is not None
        task.local_action_used = local_node is not None
        name, extra_args, free = _parse_action_node(src_node)
        module_keys = [k for k in module_keys if k not in ("action", "local_action")]
        if name:
            task.module = name
            task.module_value = src_node
            task.free_form = free
            task.args.update(extra_args)
            if src_node.kind == "scalar":
                task.free_form_node = src_node
    if module_keys:
        # 첫 키를 모듈로 — 둘 이상이면 audit 이 task-multiple-modules 로 잡는다
        module_key = module_keys[0]
        module_node = keys[module_key]
        task.module = module_key
        task.module_value = module_node
        if module_node.kind == "map":
            task.args_node = module_node
            task.args.update(_map_items(module_node))
        elif module_node.kind == "scalar":
            if Y.text_of(module_node) is not None:
                text_value = Y.text_of(module_node) or ""
                task.free_form = text_value
                task.free_form_node = module_node
                resolved_now = C.resolve_module(module_key)
                short_now = resolved_now.short
                if short_now in CMD_FAMILY_SHORT:
                    cmd_text, kv = split_command_freeform(text_value)
                    if kv:
                        task.free_form = cmd_text
                        for k, v in kv.items():
                            task.args.setdefault(k, TextNode(v, module_node.line))
                elif short_now == "meta":
                    task.meta_value = text_value
                else:
                    for k, v in _parse_kv_args(text_value).items():
                        task.args.setdefault(k, TextNode(v, module_node.line))
        elif module_node.kind == "seq":
            task.free_form = " ".join(Y.text_of(x) or "" for x in module_node.items)
            task.free_form_node = module_node
    # args: 키 (kw) — 별도 args
    args_key = keys.get("args")
    if args_key is not None and args_key.kind == "map":
        task.args.update(_map_items(args_key))
        if task.args_node is None:
            task.args_node = args_key
    # 나머지 모듈 인자 키 (모듈 키를 뺀 나머지 비키워드)
    for k in module_keys[1:]:
        task.args.setdefault(k, keys[k])
    if task.module is not None:
        task.module_resolved = C.resolve_module(task.module)
        short_resolved = task.module_resolved.short
        if task.module_resolved.short == "meta":
            task.meta_value = task.free_form or (Y.text_of(task.module_value) if task.module_value is not None else None)
        if task.free_form and (task.action_key_used or task.local_action_used):
            if short_resolved in CMD_FAMILY_SHORT:
                cmd_text, kv = split_command_freeform(task.free_form)
                task.free_form = cmd_text
                for k, v in kv.items():
                    task.args.setdefault(k, TextNode(v, task.line))
            elif short_resolved not in ("meta",):
                for k, v in _parse_kv_args(task.free_form).items():
                    task.args.setdefault(k, TextNode(v, task.line))
    # 상속 계산
    task.eff_become = (task.become if task.become is not None else
                       (ctx.become if ctx.become is not None else False))
    task.become_from = ("task" if task.become is not None else
                        (ctx.become_from if ctx.become is not None else None))
    task.eff_become_user = task.become_user or ctx.become_user or play.become_user
    task.eff_become_method = task.become_method or ctx.become_method or play.become_method
    task.eff_tags = list(dict.fromkeys(list(ctx.tags) + task.tags))
    task.eff_when = list(ctx.when) + task.when
    task.eff_ignore_errors = bool(task.ignore_errors if task.ignore_errors is not None else (ctx.ignore_errors or False))
    task.eff_check_mode = bool(task.check_mode if task.check_mode is not None else (ctx.check_mode or False))
    task.eff_no_log = bool(task.no_log if task.no_log is not None else (ctx.no_log or False))
    task.eff_delegate_to = task.delegate_to or ctx.delegate_to
    task.eff_environment = list(play.environment) + list(ctx.environment) + task.environment
    task.eff_vars = {**play.vars, **ctx.vars, **task.vars}
    return task


def _parse_action_node(node: Y.Node) -> tuple[str | None, dict[str, Y.Node], str | None]:
    """`action: copy src=a dest=b` 또는 `action: {module: copy, src: a}`."""
    if node.kind == "map":
        mapping = _map_items(node)
        name = _txt(mapping.get("module")) or ""
        rest = {k: v for k, v in mapping.items() if k != "module"}
        return (name or None), rest, None
    raw = _txt(node) or ""
    raw = raw.strip()
    if not raw:
        return None, {}, None
    head, _, tail = raw.partition(" ")
    return head.strip(), {}, tail.strip() or None


# ===================================================================== 요약 보고
def project_report(project: Project) -> list[str]:
    lines = [project.summary()]
    by_kind: dict[str, list[LoadedFile]] = {}
    for f in project.files:
        by_kind.setdefault(f.kind, []).append(f)
    for kind in (KIND_PLAYBOOK, KIND_TASKS, KIND_HANDLERS, KIND_DEFAULTS, KIND_VARS, KIND_META,
                 KIND_ARGUMENT_SPECS, KIND_REQUIREMENTS, KIND_CONFIG, KIND_INVENTORY, KIND_OTHER):
        items = by_kind.get(kind, [])
        if not items:
            continue
        lines.append(f"── {KIND_KO[kind]} {len(items)}개")
        for f in items[:40]:
            extra = " (읽지 못함)" if f.parse_error else ""
            lines.append(f"  · {f.rel}{extra}")
        if len(items) > 40:
            lines.append(f"  … 외 {len(items) - 40}개")
    if project.roles:
        lines.append("── 역할")
        for name, role in project.roles.items():
            have = ", ".join(sorted(k for k in role.files))
            lines.append(f"  · {name} — {have}")
    return lines


def list_plays_text(project: Project) -> list[str]:
    lines: list[str] = []
    for index, play in enumerate(project.plays, start=1):
        if play.import_playbook is not None:
            lines.append(f"{index}. [import_playbook] {play.import_playbook}  ({play.file}:{play.line})")
            continue
        name = play.name or "(이름 없음)"
        hosts = play.hosts if play.hosts is not None else "(hosts 없음)"
        lines.append(f"{index}. {name} — hosts: {hosts}  ({play.file}:{play.line})")
        lines.append(f"   태스크 {len(play.tasks)} · 핸들러 {len(play.handlers)} · 역할 {len(play.roles)}"
                     f" · become {'yes' if play.become else ('no' if play.become is not None else '-')}"
                     f" · serial {play.serial or '-'}")
    if not lines:
        lines.append("플레이가 없습니다")
    return lines


def task_brief(task: Task) -> str:
    label = task.name or "(name 없음)"
    module = task.module or "(모듈 없음)"
    return f"{label} [{module}] ({task.location()})"
