"""검증 도구의 순수 함수 — 프로젝트 뿌리 찾기·오류 분류·독립 대조 표."""

from __future__ import annotations

from pathlib import Path

import crosscheck as X
import corpus_probe as CP

from playbook_guard import rules as R


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_is_playbook_detects_only_hosts_or_import(tmp_path):
    pb = _write(tmp_path / "site.yml", "- name: p\n  hosts: web\n  tasks: []\n")
    imp = _write(tmp_path / "main.yml", "- import_playbook: x.yml\n")
    tasks = _write(tmp_path / "t.yml", "- name: t\n  ansible.builtin.debug:\n    msg: hi\n")
    other = _write(tmp_path / "o.yml", "name: workflow\non: push\n")
    assert CP.is_playbook(pb) and CP.is_playbook(imp)
    assert not CP.is_playbook(tasks) and not CP.is_playbook(other)


def test_project_root_prefers_nearest_marker_and_parent_refs(tmp_path):
    repo = tmp_path / "repo"
    _write(repo / "roles" / "webapp" / "tasks" / "main.yml", "- name: t\n  ansible.builtin.debug:\n    msg: hi\n")
    chapter = repo / "chapter"
    pb = _write(chapter / "site.yml", "- name: p\n  hosts: web\n  roles:\n    - webapp\n  tasks: []\n")
    assert CP.project_root(pb, repo) == repo          # chapter 에 마커가 없으면 위로 올라가 roles 를 찾는다
    _write(chapter / "inventory" / "hosts.ini", "[web]\nw1\n")
    assert CP.project_root(pb, repo) == chapter      # 가장 가까운 마커
    ref = _write(chapter / "tests" / "run.yml", "- import_playbook: ../site.yml\n")
    assert CP.project_root(ref, repo) == repo        # `../` 로 묶음 밖을 가리키면 저장소 뿌리
    solo = _write(tmp_path / "solo" / "site.yml", "- name: p\n  hosts: web\n  tasks: []\n")
    assert CP.project_root(solo, tmp_path / "solo") == tmp_path / "solo"


def test_crosscheck_tables_are_consistent_with_catalog():
    assert X.PARSE_BLOCK_RULES <= set(R.RULES)
    for lint_name, ours in X.LINT_MAP.items():
        for rule in ours:
            assert rule in R.RULES, (lint_name, rule)
            assert R.RULES[rule].severity in (R.BLOCK, R.WARN, R.HOLD, R.NOTE)


def test_classify_err_buckets():
    assert X.classify_err("[ERROR]: couldn't resolve module/action 'foo'") == "module/collection 없음"
    assert X.classify_err("ERROR! the role 'webapp' was not found") == "역할 없음"
    assert X.classify_err("ERROR! Syntax Error while loading YAML") == "YAML/문법"
    assert X.classify_err("ERROR! No playbook was found") == "플레이북 없음"
    assert X.classify_err("something odd") == "기타"


def test_lint_issue_files_normalises_paths():
    items = [{"check_name": "fqcn[action-core]", "location": {"path": "./roles/a/tasks/main.yml"}},
             {"check_name": "no-changed-when", "location": {"path": "site.yml"}},
             {"check_name": "no-changed-when", "location": {"path": "site.yml"}},
             {"type": "issue", "location": {}}]
    files = X._lint_issue_files(items)
    assert files["fqcn[action-core]"] == {"roles/a/tasks/main.yml"}
    assert files["no-changed-when"] == {"site.yml"}
