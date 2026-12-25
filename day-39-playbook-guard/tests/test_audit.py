"""규칙 엔진 — 점수·판정·비교·민감 경로·검증 계획."""

from __future__ import annotations

from playbook_guard import audit, model as M, report, rules as R
from testkit import CLEAN_ARG_SPECS, CLEAN_CFG, CLEAN_DEFAULTS, CLEAN_INV, CLEAN_ROLE_META, CLEAN_ROLE_TASKS, audit_files, clean_files, make_project, play, tasks_file


def test_clean_project_is_100_pass():
    result = audit.audit_project(make_project(clean_files()))
    assert result.score == 100 and result.verdict == "pass"
    assert result.verdict_ko() == "통과"
    assert not result.blocks and not result.warns and not result.holds
    assert result.notes  # become_user 없음 같은 참고는 남는다


def test_warn_only_gives_warn_verdict_and_score():
    files = clean_files()
    files["site.yml"] = files["site.yml"].replace("  serial: 1\n", "  serial: 1\n  strategy: free\n")
    result = audit.audit_project(make_project(files))
    assert result.verdict == "warn" and result.score == 92
    assert result.verdict_ko() == "주의"
    assert any(f.rule == "play-strategy-free" for f in result.warns)


def test_block_gives_hold_and_floor_zero():
    files = clean_files()
    files["site.yml"] = files["site.yml"].replace("hosts: web", "hosts: web\n  remote_user: root")
    result = audit.audit_project(make_project(files))
    assert result.verdict == "hold" and result.verdict_ko() == "보류"
    assert any(f.rule == "play-remote-user-root" for f in result.blocks)
    # 막음 5개 이상이면 0
    for i in range(5):
        files[f"extra{i}.yml"] = f"- name: p{i}\n  hosts: web\n  remote_user: root\n  tasks: []\n"
    assert audit.audit_project(make_project(files)).score == 0


def test_hold_alone_gives_hold_verdict():
    files = clean_files()
    files["site.yml"] = files["site.yml"].replace("    - webapp\n", "    - ghostrole\n")
    result = audit.audit_project(make_project(files))
    assert result.holds and result.verdict == "hold"
    assert any(f.rule == "dep-role-not-in-bundle" for f in result.holds)
    assert result.score == 100


def test_compare_audits_resolved_new_remaining():
    before = audit.audit_project(make_project(clean_files() | {
        "site.yml": clean_files()["site.yml"].replace("  serial: 1\n", "  serial: 1\n  strategy: free\n")
    }))
    after = audit.audit_project(make_project(clean_files()))
    diff = audit.compare_audits(before, after)
    assert diff["resolved"] == ["play-strategy-free"]
    assert diff["new"] == []
    assert "play-strategy-free" not in diff["remaining"]
    assert "become-user-missing" in diff["remaining"]   # 참고는 양쪽에 남는다
    assert diff["before_score"] == 92 and diff["after_score"] == 100
    assert diff["before_verdict"] == "주의" and diff["after_verdict"] == "통과"


def test_findings_sorted_by_severity():
    files = clean_files()
    files["site.yml"] = files["site.yml"].replace("  serial: 1\n", "  serial: 1\n  strategy: free\n  remote_user: root\n")
    result = audit.audit_project(make_project(files))
    sevs = [f.severity for f in result.findings]
    order = {R.BLOCK: 0, R.HOLD: 1, R.WARN: 2, R.NOTE: 3}
    assert sevs == sorted(sevs, key=lambda s: order[s])
    assert result.as_dict()["verdict_ko"] == "보류"
    assert isinstance(result.rules_hit, set) and "play-remote-user-root" in result.rules_hit


def test_module_unknown_is_aggregated_per_name():
    result = audit_files({"site.yml": play(
        "- name: a\n  community.nope.thing:\n    x: 1\n"
        "- name: b\n  community.nope.thing:\n    x: 2\n"
        "- name: c\n  community.other.mod:\n    y: 1\n")})
    unknown = [f for f in result.findings if f.rule == "module-unknown"]
    assert len(unknown) == 2
    details = " ".join(f.detail for f in unknown)
    assert "×2" in details and "×1" in details


def test_sensitive_report_groups_by_area():
    files = clean_files()
    files["roles/webapp/tasks/main.yml"] = tasks_file(
        "- name: sshd\n  ansible.builtin.template:\n    src: sshd_config.j2\n    dest: /etc/ssh/sshd_config\n"
        "    mode: '0644'\n    validate: /usr/sbin/sshd -t -f %s\n  become: true\n"
        "- name: fw\n  community.general.ufw:\n    rule: allow\n    port: '80'\n  become: true\n")
    project = make_project(files)
    rep = audit.sensitivity_report(project)
    assert rep["total"] >= 2
    assert rep["by_area"]["sshd"]["count"] == 1
    assert rep["by_area"]["firewall"]["count"] == 1
    assert rep["area_ko"]["sshd"] == "SSH 설정"
    text = report.sensitivity_report_text(project)
    assert "SSH 설정 1건" in text and "방화벽 1건" in text


def test_verification_plan_detects_repo_tools():
    files = clean_files()
    files["molecule/default/molecule.yml"] = "driver:\n  name: default\n"
    files["tox.ini"] = "[tox]\nenvlist = lint\n"
    files[".ansible-lint"] = "profile: production\n"
    files["Makefile"] = "test:\n\tansible-lint\n"
    files[".github/workflows/ci.yml"] = "name: ci\n"
    project = make_project(files)
    plan = audit.verification_plan(project)
    assert plan["tools"]["molecule"] and plan["tools"]["tox"] and plan["tools"]["ansible-lint"]
    assert plan["tools"]["make"] and plan["tools"]["github-actions"]
    cmds = " ".join(s["cmd"] for s in plan["steps"])
    whys = " ".join(s["why"] for s in plan["steps"])
    assert "molecule test" in cmds and "ansible-lint" in cmds
    assert "--syntax-check" in cmds and "--check --diff" in cmds
    assert "changed=0" in whys
    text = report.verification_text(project)
    assert "이 도구는 실행하지 않음" in text and "ansible-lint" in text


def test_verification_plan_without_tools():
    project = make_project(clean_files())
    plan = audit.verification_plan(project)
    assert not plan["tools"]["molecule"] and not plan["tools"]["tox"]
    assert plan["steps"][0]["cmd"].startswith("ansible-playbook --syntax-check")


def test_secret_values_never_appear_in_reports():
    files = clean_files()
    files["group_vars/all.yml"] = "db_password: VerySecretValue123\n"
    project = make_project(files)
    result = audit.audit_project(project)
    text = "\n".join([
        report.audit_text(project, result, limit=100),
        report.secret_report_text(project),
        report.become_report_text(project),
        report.yaml_report_text(project),
        report.module_report_text(project),
        report.effective_task_text(project, "1"),
    ])
    assert "VerySecretValue123" not in text
    assert "secret-var-plaintext" in text
    assert "db_password" in text  # 이름은 보여 준다


def test_redact_args_hides_secret_keys():
    project = make_project(clean_files() | {
        "roles/webapp/tasks/main.yml": tasks_file(
            "- name: login\n  ansible.builtin.uri:\n    url: https://x/\n    password: \"{{ vault_pw }}\"\n"
            "    headers:\n      Authorization: Bearer abc\n  no_log: true\n  become: true\n")
    })
    task = project.all_tasks()[0]
    args = report._redact_args(task)
    assert args["password"] == "***"
    assert args["url"] == "https://x/"


def test_effective_task_lookup_by_name_and_index():
    project = make_project(clean_files())
    by_name = report.effective_task_text(project, "ping")
    assert "ansible.builtin.debug" in by_name and "become: False" in by_name
    by_index = report.effective_task_text(project, "1")
    assert "유효값" in by_index
    try:
        report.effective_task_text(project, "no-such-task")
    except KeyError as exc:
        assert "no-such-task" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("KeyError 가 나야 한다")


def test_yaml_report_text_lists_issues_and_traps():
    project = make_project({"site.yml": play("- name: t\n  ansible.builtin.file:\n    path: /x\n    state: file\n    mode: 644\n")})
    text = report.yaml_report_text(project)
    assert "yaml11-mode-bare-int" in text and "0644" in text
    assert "YAML 1.1" in text


def test_play_become_module_handler_reports_render():
    project = make_project(clean_files())
    for fn in (report.play_report_text, report.become_report_text, report.module_report_text,
               report.secret_report_text, report.idempotency_report_text, report.handler_report_text,
               report.dependency_report_text, report.config_report_text):
        text = fn(project)
        assert isinstance(text, str) and text.strip()
    assert "플레이" in report.play_report_text(project)
    assert "ansible.builtin.template" in report.module_report_text(project)
    assert "webapp" in report.dependency_report_text(project)
    assert "host_key_checking = True" in report.config_report_text(project)


def test_handler_report_lists_role_handlers():
    files = clean_files()
    files["roles/webapp/handlers/main.yml"] = tasks_file("- name: restart webapp\n  ansible.builtin.systemd:\n    name: webapp\n    state: restarted\n  become: true\n")
    files["roles/webapp/tasks/main.yml"] = CLEAN_ROLE_TASKS.replace("  become: true\n", "  become: true\n  notify: restart webapp\n")
    project = make_project(files)
    text = report.handler_report_text(project)
    assert "restart webapp" in text and "role-handler:webapp" in text
    assert "handler-unused" not in text


def test_overview_and_catalog_and_explain():
    text = report.overview_text(28)
    assert "무엇을 하지 않나" in text and "ansible-lint" in text
    cat = report.catalog_text()
    assert "합계 133종" in cat and "yaml11" in cat and "sensitive" in cat
    only = report.catalog_text("secret")
    assert "secret-var-plaintext" in only and "parse-yaml-invalid" not in only
    exp = report.explain_text("yaml11-mode-bare-int")
    assert "mode" in exp and "막음" in exp and "근거" in exp


def test_limit_notes_and_limitations_in_audit_text():
    project = make_project(clean_files())
    result = audit.audit_project(project)
    text = report.audit_text(project, result, limit=1)
    assert "한계:" in text and result.summary_line() in text
    grouped = report.audit_text(project, result, grouped=True, limit=2)
    assert "── 참고" in grouped
