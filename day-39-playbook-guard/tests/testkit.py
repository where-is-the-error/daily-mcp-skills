"""테스트 도구 — 플레이북 한 줄을 재빨리 묶음으로 만들고 재는 도우미."""

from __future__ import annotations

from pathlib import Path

from playbook_guard import audit, model as M

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


def indent(text: str, spaces: int) -> str:
    pad = " " * spaces
    return "\n".join((pad + line) if line.strip() else line for line in text.strip("\n").splitlines())


def play(tasks: str = "", extra: str = "", hosts: str = "web", name: str = "p") -> str:
    """`- name:` 으로 시작하는 태스크 블록을 플레이 하나로 감싼다."""
    head = f"- name: {name}\n  hosts: {hosts}\n"
    if extra.strip():
        head += indent(extra, 2) + "\n"
    head += "  tasks:\n"
    if tasks.strip():
        head += indent(tasks, 4) + "\n"
    else:
        head += "    []\n"
    return head


def tasks_file(tasks: str) -> str:
    """`- name:` 블록을 태스크 파일로 (역할 tasks/main.yml 등)."""
    return "---\n" + tasks.strip("\n") + "\n"


def make_project(files: dict[str, str]) -> M.Project:
    project = M.Project()
    for name, text in files.items():
        M.add_text(project, text, name)
    M._rebuild_roles(project)
    M.build_plays(project)
    return project


def audit_files(files: dict[str, str]) -> audit.AuditResult:
    return audit.audit_project(make_project(files))


def rules_hit(files: dict[str, str]) -> set[str]:
    return {f.rule for f in audit_files(files).findings}


def findings_for(files: dict[str, str], rule_id: str) -> list[audit.Finding]:
    return [f for f in audit_files(files).findings if f.rule == rule_id]


def load_example(name: str) -> M.Project:
    project = M.Project()
    M.load_project_dir(project, EXAMPLES / name)
    M.build_plays(project)
    return project


# 자주 쓰는 조각
CLEAN_SITE = """---
- name: deploy web
  hosts: web
  serial: 1
  roles:
    - webapp
  tasks:
    - name: ping
      ansible.builtin.debug:
        msg: ok
"""
CLEAN_CFG = """[defaults]
inventory = inventory/hosts.ini
host_key_checking = True
remote_user = deploy
"""
CLEAN_INV = """[web]
w1 ansible_host=10.0.0.1 ansible_user=deploy
w2 ansible_host=10.0.0.2 ansible_user=deploy
"""
CLEAN_ROLE_TASKS = """---
- name: write config
  ansible.builtin.template:
    src: app.conf.j2
    dest: /etc/webapp/app.conf
    mode: "0644"
  become: true
"""
CLEAN_ROLE_META = """---
galaxy_info:
  author: ops
  description: webapp
  license: MIT
  min_ansible_version: "2.17"
  platforms:
    - name: Ubuntu
      versions:
        - "24.04"
"""
CLEAN_ARG_SPECS = """---
argument_specs:
  main:
    short_description: webapp
    options:
      webapp_port:
        type: int
        default: 8080
"""
CLEAN_DEFAULTS = """---
webapp_port: 8080
"""


def clean_files() -> dict[str, str]:
    return {
        "ansible.cfg": CLEAN_CFG,
        "inventory/hosts.ini": CLEAN_INV,
        "site.yml": CLEAN_SITE,
        "roles/webapp/tasks/main.yml": CLEAN_ROLE_TASKS,
        "roles/webapp/meta/main.yml": CLEAN_ROLE_META,
        "roles/webapp/meta/argument_specs.yml": CLEAN_ARG_SPECS,
        "roles/webapp/defaults/main.yml": CLEAN_DEFAULTS,
    }
