"""묶음 모델 — 분류·인벤토리·ansible.cfg·플레이·역할·상속·include."""

from __future__ import annotations

from pathlib import Path

import pytest

from playbook_guard import model as M
from testkit import clean_files, indent, make_project, play, tasks_file


# ------------------------------------------------------------------ 분류
def test_classify_common_paths():
    doc = M.Y.compose("- name: t\n  ansible.builtin.debug:\n    msg: hi\n")
    assert M.classify("site.yml", "", doc) == M.KIND_TASKS
    assert M.classify("roles/webapp/tasks/main.yml", "", doc) == M.KIND_TASKS
    assert M.classify("roles/webapp/handlers/main.yml", "", doc) == M.KIND_HANDLERS
    assert M.classify("roles/webapp/defaults/main.yml", "", M.Y.compose("x: 1\n")) == M.KIND_DEFAULTS
    assert M.classify("roles/webapp/vars/main.yml", "", M.Y.compose("x: 1\n")) == M.KIND_VARS
    assert M.classify("roles/webapp/meta/main.yml", "", M.Y.compose("galaxy_info: {}\n")) == M.KIND_META
    assert M.classify("roles/webapp/meta/argument_specs.yml", "", M.Y.compose("argument_specs: {}\n")) == M.KIND_ARGUMENT_SPECS
    assert M.classify("group_vars/all.yml", "", M.Y.compose("x: 1\n")) == M.KIND_VARS
    assert M.classify("host_vars/w1.yml", "", M.Y.compose("x: 1\n")) == M.KIND_VARS
    assert M.classify("requirements.yml", "", M.Y.compose("roles: []\n")) == M.KIND_REQUIREMENTS
    assert M.classify("ansible.cfg", "", None) == M.KIND_CONFIG
    assert M.classify(".github/workflows/ci.yml", "", M.Y.compose("name: ci\n")) == M.KIND_OTHER
    assert M.classify("galaxy.yml", "", M.Y.compose("name: x\n")) == M.KIND_OTHER


def test_classify_playbook_by_hosts_and_import():
    pb = M.classify("site.yml", "", M.Y.compose("- hosts: web\n  tasks: []\n"))
    assert pb == M.KIND_PLAYBOOK
    imp = M.classify("main.yml", "", M.Y.compose("- import_playbook: other.yml\n"))
    assert imp == M.KIND_PLAYBOOK
    hinted = M.classify("x.yml", "", M.Y.compose("- name: p\n  tasks: []\n"))
    assert hinted == M.KIND_PLAYBOOK


def test_classify_map_root_playbook_and_tasks():
    assert M.classify("site.yml", "", M.Y.compose("hosts: web\n")) == M.KIND_PLAYBOOK
    task_map = M.classify("t.yml", "", M.Y.compose("name: x\nansible.builtin.debug:\n  msg: hi\n"))
    assert task_map == M.KIND_TASKS


def test_classify_yaml_inventory():
    doc = M.Y.compose("all:\n  children:\n    web:\n      hosts:\n        w1: {}\n")
    assert M.classify("inv.yml", "", doc) == M.KIND_INVENTORY


# --------------------------------------------------------------- 인벤토리
def test_ini_inventory_groups_children_vars():
    project = make_project({
        "inventory/hosts.ini": (
            "# comment\n[web]\nw1 ansible_host=10.0.0.1 ansible_user=deploy\nw2 ansible_host=10.0.0.2\n\n"
            "[db]\nd1 ansible_host=10.0.0.9\n\n[prod:children]\nweb\ndb\n\n[prod:vars]\nansible_user=deploy\n"
        ),
        "site.yml": play("- name: t\n  ansible.builtin.debug:\n    msg: hi"),
    })
    inv = project.inventory
    assert inv is not None
    assert inv.groups["web"] == {"w1", "w2"}
    assert inv.groups["db"] == {"d1"}
    assert inv.children["prod"] == {"web", "db"}
    assert inv.group_vars["prod"]["ansible_user"] == "deploy"
    assert inv.host_vars["w1"]["ansible_host"] == "10.0.0.1"
    assert inv.all_hosts() == {"w1", "w2", "d1"}


def test_inventory_match_patterns():
    project = make_project({
        "inventory/hosts.ini": "[web]\nw1\nw2\n[db]\nd1\n[prod:children]\nweb\ndb\n",
        "site.yml": play("- name: t\n  ansible.builtin.debug:\n    msg: hi"),
    })
    inv = project.inventory
    assert inv.match("all") == {"w1", "w2", "d1"}
    assert inv.match("web") == {"w1", "w2"}
    assert inv.match("prod") == {"w1", "w2", "d1"}
    assert inv.match("web:db") == {"w1", "w2", "d1"}
    assert inv.match("prod:!db") == {"w1", "w2"}
    assert inv.match("w*") == {"w1", "w2"}
    assert inv.match("web[0]") == {"w1", "w2"}
    assert inv.match("nope") == set()
    assert inv.match("") == set()


def test_yaml_inventory():
    project = make_project({
        "inventory/hosts.yml": (
            "all:\n  vars:\n    ansible_user: deploy\n  children:\n    web:\n      hosts:\n"
            "        w1:\n          ansible_host: 10.0.0.1\n      children:\n        edge:\n          hosts:\n            e1: {}\n"
        ),
        "site.yml": play("- name: t\n  ansible.builtin.debug:\n    msg: hi"),
    })
    inv = project.inventory
    assert inv.match("web") == {"w1", "e1"}
    assert inv.match("edge") == {"e1"}
    assert inv.host_vars["w1"]["ansible_host"] == "10.0.0.1"
    assert inv.group_vars["all"]["ansible_user"] == "deploy"


def test_multiple_inventories_are_unioned():
    project = make_project({
        "inventories/vagrant/inventory": "[lamp_db]\n192.168.56.5\n",
        "inventories/cloud/inventory": "[cloud]\nc1\n",
        "site.yml": play("- name: t\n  ansible.builtin.debug:\n    msg: hi", hosts="lamp_db"),
    })
    assert project.match_hosts("lamp_db") == {"192.168.56.5"}
    assert project.match_hosts("cloud") == {"c1"}
    assert len(project.inventories) == 2


# --------------------------------------------------------------- ansible.cfg
def test_ansible_cfg_parse():
    project = make_project({"ansible.cfg": "[defaults]\nInventory = inventory/hosts.ini\nHOST_KEY_CHECKING=False\n[ssh_connection]\nssh_args = -o X=1\n",
                            "inventory/hosts.ini": "[web]\nw1\n"})
    assert project.config["defaults"]["inventory"] == "inventory/hosts.ini"
    assert project.config["defaults"]["host_key_checking"] == "False"
    assert project.config["ssh_connection"]["ssh_args"] == "-o X=1"


# ---------------------------------------------------------------- 플레이
def test_play_parse_fields():
    project = make_project({
        "site.yml": (
            "---\n- name: deploy\n  hosts: web\n  become: true\n  become_user: app\n  remote_user: deploy\n"
            "  serial: 2\n  strategy: linear\n  gather_facts: false\n  max_fail_percentage: 10\n"
            "  tags: [deploy]\n  vars:\n    app_env: prod\n  pre_tasks:\n    - name: pre\n      ansible.builtin.debug:\n        msg: pre\n"
            "  roles:\n    - webapp\n  tasks:\n    - name: t\n      ansible.builtin.debug:\n        msg: hi\n"
            "  post_tasks:\n    - name: post\n      ansible.builtin.debug:\n        msg: post\n"
            "  handlers:\n    - name: h\n      ansible.builtin.debug:\n        msg: h\n"
        ),
        "roles/webapp/tasks/main.yml": tasks_file("- name: r\n  ansible.builtin.debug:\n    msg: r"),
    })
    p = project.plays[0]
    assert p.name == "deploy" and p.hosts == "web"
    assert p.become is True and p.become_user == "app" and p.remote_user == "deploy"
    assert p.serial == "2" and p.strategy == "linear" and p.gather_facts is False
    assert p.max_fail_percentage == "10"
    assert p.tags == ["deploy"]
    assert p.vars["app_env"].value == "prod"
    assert [t.source for t in p.tasks] == ["pre", "role:webapp", "play", "post"]
    assert [t.name for t in p.tasks] == ["pre", "r", "t", "post"]
    assert len(p.handlers) == 1 and p.handlers[0].name == "h"


def test_unknown_play_keys_recorded():
    project = make_project({"site.yml": "- name: p\n  hosts: web\n  host: db\n  tasks: []\n"})
    assert project.plays[0].unknown_keys == [("host", 3)]


def test_missing_hosts_and_empty_play():
    project = make_project({"site.yml": "- name: p\n  tasks: []\n- name: q\n  hosts: web\n"})
    assert project.plays[0].missing_hosts
    assert project.plays[1].empty and not project.plays[1].missing_hosts


def test_import_playbook_expands_and_missing():
    project = make_project({
        "site.yml": "- name: main\n  import_playbook: parts/web.yml\n",
        "parts/web.yml": play("- name: t\n  ansible.builtin.debug:\n    msg: hi"),
    })
    assert [p.name for p in project.plays] == ["main", "p"]
    assert project.plays[0].import_playbook == "parts/web.yml"
    assert not project.missing_refs

    broken = make_project({"site.yml": "- import_playbook: nope.yml\n"})
    assert broken.missing_refs and broken.missing_refs[0][2] == "import_playbook"
    assert broken.plays[0].import_playbook == "nope.yml"


# ------------------------------------------------------------- 자유 형식 인자
def test_freeform_kv_args_are_parsed():
    project = make_project({"site.yml": play("- name: c\n  ansible.builtin.copy: src=a.txt dest=/etc/a.txt mode=0644 owner=root")})
    task = project.all_tasks()[0]
    assert task.module == "ansible.builtin.copy"
    assert task.arg_text("src") == "a.txt"
    assert task.arg_text("dest") == "/etc/a.txt"
    assert task.arg_text("mode") == "0644"
    assert task.arg_text("owner") == "root"
    assert task.free_form == "src=a.txt dest=/etc/a.txt mode=0644 owner=root"


def test_command_freeform_keeps_cmd_and_lifts_kv():
    project = make_project({"site.yml": play("- name: c\n  ansible.builtin.command: /usr/bin/foo --bar creates=/tmp/x chdir=/srv")})
    task = project.all_tasks()[0]
    assert task.free_form == "/usr/bin/foo --bar"
    assert task.cmd_text() == "/usr/bin/foo --bar"
    assert task.arg_text("creates") == "/tmp/x"
    assert task.arg_text("chdir") == "/srv"


def test_shell_quoted_freeform():
    project = make_project({"site.yml": play('- name: c\n  ansible.builtin.shell: "echo \'a b\' | wc -l"')})
    task = project.all_tasks()[0]
    assert "echo" in task.cmd_text()


def test_action_and_local_action_keys():
    project = make_project({"site.yml": play(
        "- name: a\n  action: ansible.builtin.command /bin/true creates=/tmp/x\n"
        "- name: b\n  local_action: ansible.builtin.debug msg=hi")})
    a, b = project.all_tasks()
    assert a.module == "ansible.builtin.command" and a.action_key_used
    assert a.arg_text("creates") == "/tmp/x"
    assert b.module == "ansible.builtin.debug" and b.local_action_used


def test_multiple_module_keys_and_no_module_detected():
    project = make_project({"site.yml": play(
        "- name: two\n  ansible.builtin.command: /bin/true\n  ansible.builtin.shell: /bin/true\n"
        "- name: none\n  tags:\n    - a")})
    two, none = project.all_tasks()
    assert two.module == "ansible.builtin.command"
    assert none.module is None


def test_args_key_merges_into_args():
    project = make_project({"site.yml": play(
        "- name: c\n  ansible.builtin.command:\n    cmd: /bin/true\n  args:\n    creates: /tmp/x\n")})
    task = project.all_tasks()[0]
    assert task.arg_text("creates") == "/tmp/x"


# --------------------------------------------------------------- 상속
def test_become_inheritance_play_block_task():
    project = make_project({"site.yml": play(
        "- name: plain\n  ansible.builtin.debug:\n    msg: a\n"
        "- name: blocky\n  become: true\n  become_user: app\n  block:\n"
        "    - name: inside\n      ansible.builtin.debug:\n        msg: b\n"
        "    - name: override\n      ansible.builtin.debug:\n        msg: c\n      become: false\n",
        extra="become: true\nbecome_user: root\n")})
    tasks = project.all_tasks()
    assert [t.name for t in tasks] == ["plain", "inside", "override"]
    assert tasks[0].eff_become and tasks[0].become_from == "play"
    assert tasks[1].eff_become and tasks[1].eff_become_user == "app" and tasks[1].become_from == "block"
    assert tasks[2].eff_become is False and tasks[2].become_from == "task"


def test_when_tags_nolog_checkmode_delegate_environment_inheritance():
    project = make_project({"site.yml": play(
        "- name: blk\n  when: ansible_facts.os_family == 'Debian'\n  tags: [a]\n  no_log: true\n  check_mode: false\n"
        "  delegate_to: localhost\n  environment:\n    FOO: bar\n  block:\n"
        "    - name: inner\n      ansible.builtin.debug:\n        msg: hi\n      tags: [b]\n      when: x is defined\n",
        extra="tags: [root]\n")})
    task = project.all_tasks()[0]
    assert task.eff_tags == ["root", "a", "b"]
    assert len(task.eff_when) == 2
    assert task.eff_no_log is True and task.eff_check_mode is False
    assert task.eff_delegate_to == "localhost"
    assert len(task.eff_environment) == 1


def test_rescue_and_always_are_flattened_with_context():
    project = make_project({"site.yml": play(
        "- name: blk\n  become: true\n  become_user: app\n  block:\n"
        "    - name: try\n      ansible.builtin.command: /bin/true\n      creates: /tmp/x\n"
        "  rescue:\n    - name: rescue\n      ansible.builtin.debug:\n        msg: r\n"
        "  always:\n    - name: always\n      ansible.builtin.debug:\n        msg: a\n")})
    assert [t.name for t in project.all_tasks()] == ["try", "rescue", "always"]
    assert all(t.eff_become and t.eff_become_user == "app" for t in project.all_tasks())


# --------------------------------------------------------------- 역할
def test_role_expansion_and_handlers():
    project = make_project({
        "site.yml": "- name: p\n  hosts: web\n  roles:\n    - role: webapp\n      become: true\n      become_user: app\n      tags: [r]\n  tasks: []\n",
        "roles/webapp/tasks/main.yml": tasks_file("- name: rt\n  ansible.builtin.debug:\n    msg: hi"),
        "roles/webapp/handlers/main.yml": tasks_file("- name: restart webapp\n  ansible.builtin.debug:\n    msg: h"),
    })
    play_obj = project.plays[0]
    assert [t.name for t in play_obj.tasks] == ["rt"]
    assert play_obj.tasks[0].source == "role:webapp" and play_obj.tasks[0].role == "webapp"
    assert play_obj.tasks[0].eff_become and play_obj.tasks[0].eff_become_user == "app"
    assert "r" in play_obj.tasks[0].eff_tags
    assert [h.name for h in play_obj.handlers] == ["restart webapp"]
    assert play_obj.handlers[0].source == "role-handler:webapp"


def test_role_dependencies_expanded_first():
    project = make_project({
        "site.yml": "- name: p\n  hosts: web\n  roles:\n    - app\n  tasks: []\n",
        "roles/app/tasks/main.yml": tasks_file("- name: app task\n  ansible.builtin.debug:\n    msg: a"),
        "roles/app/meta/main.yml": "galaxy_info:\n  author: a\ndependencies:\n  - base\n",
        "roles/app/defaults/main.yml": "x: 1\n",
        "roles/app/meta/argument_specs.yml": "argument_specs: {}\n",
        "roles/base/tasks/main.yml": tasks_file("- name: base task\n  ansible.builtin.debug:\n    msg: b"),
        "roles/base/meta/main.yml": "galaxy_info:\n  author: a\n",
    })
    assert [t.name for t in project.plays[0].tasks] == ["base task", "app task"]


def test_role_cycle_does_not_recurse_forever():
    project = make_project({
        "site.yml": "- name: p\n  hosts: web\n  roles:\n    - a\n  tasks: []\n",
        "roles/a/tasks/main.yml": tasks_file("- name: a\n  ansible.builtin.debug:\n    msg: a"),
        "roles/a/meta/main.yml": "dependencies:\n  - b\n",
        "roles/b/tasks/main.yml": tasks_file("- name: b\n  ansible.builtin.debug:\n    msg: b"),
        "roles/b/meta/main.yml": "dependencies:\n  - a\n",
    })
    assert sorted(t.name for t in project.plays[0].tasks) == ["a", "b"]


def test_include_role_and_missing_role():
    project = make_project({
        "site.yml": play("- name: inc\n  ansible.builtin.include_role:\n    name: webapp\n"
                         "- name: ghost\n  ansible.builtin.include_role:\n    name: ghostrole\n"),
        "roles/webapp/tasks/main.yml": tasks_file("- name: rt\n  ansible.builtin.debug:\n    msg: hi"),
    })
    names = [t.name for t in project.plays[0].tasks]
    assert "rt" in names
    assert any(role == "ghostrole" for _, _, role in project.unresolved_roles)


def test_root_role_repo_is_recognised(tmp_path: Path):
    (tmp_path / "tasks").mkdir()
    (tmp_path / "meta").mkdir()
    (tmp_path / "tasks" / "main.yml").write_text(tasks_file("- name: t\n  ansible.builtin.debug:\n    msg: hi"))
    (tmp_path / "meta" / "main.yml").write_text("galaxy_info:\n  author: a\n")
    project = M.Project()
    M.load_project_dir(project, tmp_path)
    assert tmp_path.name in project.roles
    kinds = {f.rel: f.kind for f in project.files}
    assert kinds["tasks/main.yml"] == M.KIND_TASKS
    assert kinds["meta/main.yml"] == M.KIND_META


# --------------------------------------------------------------- include
def test_include_tasks_static_expansion_inherits():
    project = make_project({
        "site.yml": "- name: p\n  hosts: web\n  become: true\n  become_user: app\n  tasks:\n"
                    "    - name: inc\n      ansible.builtin.import_tasks:\n        file: tasks/extra.yml\n"
                    "      tags: [x]\n",
        "tasks/extra.yml": tasks_file("- name: extra\n  ansible.builtin.debug:\n    msg: hi"),
    })
    tasks = project.plays[0].tasks
    assert [t.name for t in tasks] == ["inc", "extra"]
    extra = tasks[1]
    assert extra.source == "tasks:tasks/extra.yml"
    assert extra.eff_become and extra.eff_become_user == "app"
    assert "x" in extra.eff_tags


def test_include_tasks_missing_dynamic_and_extension_fallback():
    missing = make_project({"site.yml": play("- name: inc\n  ansible.builtin.include_tasks: nope.yml")})
    assert missing.missing_refs and missing.missing_refs[0][2] == "include_tasks"
    dynamic = make_project({"site.yml": play('- name: inc\n  ansible.builtin.include_tasks: "{{ which }}.yml"')})
    assert dynamic.dynamic_refs
    fallback = make_project({
        "site.yml": play("- name: inc\n  ansible.builtin.include_tasks: extra"),
        "extra.yml": tasks_file("- name: extra\n  ansible.builtin.debug:\n    msg: hi"),
    })
    assert not fallback.missing_refs
    assert [t.name for t in fallback.plays[0].tasks] == ["inc", "extra"]


def test_vars_files_missing_and_extensionless_group_vars():
    project = make_project({
        "site.yml": "- name: p\n  hosts: web\n  vars_files:\n    - group_vars/all\n  tasks: []\n",
        "group_vars/all": "app_env: production\n",
    })
    assert not project.missing_refs
    assert any(rel == "group_vars/all" for rel, _ in project.var_files)

    broken = make_project({"site.yml": "- name: p\n  hosts: web\n  vars_files:\n    - group_vars/nope.yml\n  tasks: []\n"})
    assert broken.missing_refs and broken.missing_refs[0][2] == "vars_files"


# ------------------------------------------------------------- 핸들러·기타
def test_handler_notify_lists_and_listen():
    project = make_project({"site.yml": "- name: p\n  hosts: web\n  handlers:\n"
                                        "    - name: restart app\n      ansible.builtin.debug:\n        msg: h\n"
                                        "      listen: app changed\n  tasks:\n"
                                        "    - name: t\n      ansible.builtin.debug:\n        msg: hi\n      notify:\n"
                                        "        - restart app\n        - app changed\n        - '{{ dyn }}'\n"})
    task = project.plays[0].tasks[0]
    assert [n for n, _ in task.notify] == ["restart app", "app changed"]
    assert [n for n, _ in task.notify_dynamic] == ["{{ dyn }}"]
    assert project.plays[0].handlers[0].listen == ["app changed"]


def test_cmd_text_variants():
    project = make_project({"site.yml": play(
        "- name: a\n  ansible.builtin.command: /bin/one\n"
        "- name: b\n  ansible.builtin.command:\n    cmd: /bin/two\n"
        "- name: c\n  ansible.builtin.command:\n    argv: [/bin/three, --x]\n")})
    a, b, c = project.all_tasks()
    assert a.cmd_text() == "/bin/one"
    assert b.cmd_text() == "/bin/two"
    assert c.cmd_text() == "/bin/three --x"


def test_load_project_dir_skips_and_counts_examples():
    project = M.Project()
    M.load_project_dir(project, Path(__file__).resolve().parents[1] / "examples" / "before")
    M.build_plays(project)
    assert len(project.plays) == 1 and len(project.roles) == 1
    assert len(project.all_tasks()) == 16 and len(project.all_handlers()) == 1
    assert len(project.inventory_files) == 1 and project.inventory is not None
    assert project.config is not None and project.requirements is not None


def test_clean_files_are_pass():
    from playbook_guard import audit
    result = audit.audit_project(make_project(clean_files()))
    assert result.verdict == "pass" and result.score == 100
