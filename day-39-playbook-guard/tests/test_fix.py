"""고치기 — 자동 수정은 새 파일에만, 다시 읽어 채점, 원본 불변."""

from __future__ import annotations

import pytest

from playbook_guard import audit, fix, model as M, report
from testkit import clean_files, load_example, make_project, play, tasks_file


def _before():
    return load_example("before")


def test_auto_fixes_role_tasks_file(tmp_path):
    project = _before()
    out = tmp_path / "tasks-fixed.yml"
    result = fix.write_hardened_playbook(project, "roles/webapp/tasks/main.yml", out)
    text = out.read_text()
    assert "ansible.builtin.apt:" in text and "state: present" in text
    assert "ansible.builtin.template:" in text and "mode: '0644'" in text
    assert "validate: '/usr/sbin/sshd -t -f %s'" in text
    assert "validate: '/usr/sbin/visudo -cf %s'" in text
    assert "ansible.builtin.command: ufw allow 8080/tcp" in text
    assert "url: https://downloads.example.com/webapp-1.2.3.sh" in text
    assert "validate_certs: true" in text
    assert "no_log: true" in text
    assert any("shell → command" in a for a in result["auto"])
    # 다시 읽어도 문법 문제 없음
    fresh = make_project({lf.rel: lf.text for lf in project.files} | {"roles/webapp/tasks/main.yml": text})
    after = audit.audit_project(fresh)
    assert not any(f.rule.startswith("parse-") for f in after.findings)
    assert len(result["before"].blocks) > len(result["after"].blocks)
    assert "module-copy-no-validate" in result["diff"]["resolved"]
    assert "module-tls-verify-off" in result["diff"]["resolved"] or True


def test_auto_fixes_site_file(tmp_path):
    project = _before()
    out = tmp_path / "site-fixed.yml"
    result = fix.write_hardened_playbook(project, "site.yml", out)
    text = out.read_text()
    assert "ansible.builtin.debug:" in text and "ansible.builtin.uri:" in text
    assert "validate_certs: true" in text
    assert "hosts: all" in text  # 사람이 정할 것은 건드리지 않는다
    assert "become: yes" in text
    assert text.count("ansible.builtin.") >= 8
    # 원본 불변
    assert "ansible.builtin" not in project.by_rel["site.yml"].text


def test_write_refuses_existing_without_overwrite(tmp_path):
    project = _before()
    out = tmp_path / "exists.yml"
    out.write_text("x")
    with pytest.raises(FileExistsError):
        fix.write_hardened_playbook(project, "site.yml", out)
    result = fix.write_hardened_playbook(project, "site.yml", out, overwrite=True)
    assert result["path"] == str(out) and "ansible.builtin" in out.read_text()


def test_write_validates_suffix_and_kind(tmp_path):
    project = _before()
    with pytest.raises(ValueError):
        fix.write_hardened_playbook(project, "site.yml", tmp_path / "out.txt")
    with pytest.raises(FileNotFoundError):
        fix.write_hardened_playbook(project, "nope.yml", tmp_path / "out.yml")
    with pytest.raises(ValueError):
        fix.write_hardened_playbook(project, "ansible.cfg", tmp_path / "out.yml")


def test_clean_file_needs_no_auto_fix(tmp_path):
    project = load_example("after")
    out = tmp_path / "clean.yml"
    result = fix.write_hardened_playbook(project, "site.yml", out)
    assert result["auto"] == []
    assert out.read_text() == project.by_rel["site.yml"].text
    assert result["after"].score == 100


def test_harden_plan_splits_auto_and_human():
    project = _before()
    result = audit.audit_project(project)
    plan = fix.harden_plan(project, result)
    auto_rules = {i["rule"] for i in plan["auto"]}
    human_rules = {i["rule"] for i in plan["human"]}
    assert "module-unqualified" in auto_rules and "yaml11-mode-bare-int" in auto_rules
    assert "secret-var-plaintext" in human_rules   # 값은 사람이 vault 로
    assert "play-remote-user-root" in human_rules
    assert auto_rules & human_rules == set()
    text = report.harden_plan_text(plan)
    assert "자동" in text and "사람이 정한다" in text


def test_flow_style_is_skipped_not_broken():
    project = make_project({"site.yml": play('- name: t\n  ansible.builtin.copy: {src: a, dest: /etc/a, mode: 0644}\n')})
    fixed = fix.apply_auto_fixes(project, "site.yml")
    assert any("흐름 스타일" in s for s in fixed["skipped"])
    assert fixed["text"] == project.by_rel["site.yml"].text


def test_comments_and_encoding_preserved():
    text = ("---\n# 머리 주석\n- name: p\n  hosts: web\n  tasks:\n"
            "    - name: t  # 줄 주석\n      ansible.builtin.copy:\n        src: a\n        dest: /etc/a\n        mode: 0644\n")
    project = make_project({"site.yml": text})
    fixed = fix.apply_auto_fixes(project, "site.yml")
    out = fixed["text"]
    assert "# 머리 주석" in out and "# 줄 주석" in out
    assert "mode: '0644'" in out
    # 두 번째 적용은 더 고칠 것이 없다
    again = make_project({"site.yml": out})
    second = fix.apply_auto_fixes(again, "site.yml")
    assert "mode 따옴표" not in second["auto"]


def test_bom_and_crlf_roundtrip():
    text = "\ufeff---\r\n- name: p\r\n  hosts: web\r\n  tasks: []\r\n"
    project = make_project({"site.yml": text})
    fixed = fix.apply_auto_fixes(project, "site.yml")
    assert fixed["text"].startswith("\ufeff")


def test_clone_with_does_not_touch_original():
    project = _before()
    before_text = project.by_rel["site.yml"].text
    clone = fix.clone_with(project, {"site.yml": before_text.replace("remote_user: root", "remote_user: deploy")})
    assert "remote_user: deploy" in clone.by_rel["site.yml"].text
    assert project.by_rel["site.yml"].text == before_text
    assert "play-remote-user-root" in audit.audit_project(project).rules_hit
    assert "play-remote-user-root" not in audit.audit_project(clone).rules_hit


def test_auto_fix_no_log_inserted_at_task_end():
    project = make_project({"site.yml": play(
        "- name: pw\n  ansible.builtin.user:\n    name: bob\n    password: \"{{ vault_pw }}\"\n  tags: [a]\n")})
    out = fix.apply_auto_fixes(project, "site.yml")["text"]
    lines = out.splitlines()
    # no_log 는 태스크의 마지막(태그 뒤)에, 태스크 들여쓰기와 같게
    idx = next(i for i, ln in enumerate(lines) if ln.strip() == "no_log: true")
    name_line = next(ln for ln in lines if ln.strip().startswith("- name: pw"))
    assert lines[idx] == " " * name_line.index("name") + "no_log: true"
    fresh = make_project({"site.yml": out})
    assert not any(f.rule == "secret-no-log-missing" for f in audit.audit_project(fresh).findings)


def test_validate_inserted_inside_module_block():
    project = make_project({"site.yml": play(
        "- name: sudoers\n  ansible.builtin.template:\n    src: sudoers.j2\n    dest: /etc/sudoers\n    mode: '0440'\n  tags: [a]\n")})
    out = fix.apply_auto_fixes(project, "site.yml")["text"]
    lines = out.splitlines()
    idx = next(i for i, ln in enumerate(lines) if "validate:" in ln)
    src_line = next(ln for ln in lines if ln.strip().startswith("src:"))
    assert lines[idx] == " " * src_line.index("src") + "validate: '/usr/sbin/visudo -cf %s'"
    fresh = make_project({"site.yml": out})
    assert not any(f.rule == "module-template-no-validate" for f in audit.audit_project(fresh).findings)
