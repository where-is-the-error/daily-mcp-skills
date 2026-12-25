"""규칙 배터리 — 카탈로그의 133개 규칙을 하나씩 실제로 걸리게 해 본다.

각 규칙마다 가장 작은 플레이북 묶음(대개 파일 하나)을 만들고, 그 규칙이 정확히
카탈로그의 심각도로 나오는지 본다. 카탈로그에 규칙을 더하면 여기에도 짝이 없으면 실패한다.
"""

from __future__ import annotations

import pytest

from playbook_guard import rules as R
from testkit import audit_files, play, tasks_file

T = play  # 짧게


def _task(tasks: str, extra: str = "", hosts: str = "web") -> dict[str, str]:
    return {"site.yml": play(tasks, extra=extra, hosts=hosts)}


def _inventory(text: str) -> dict[str, str]:
    return {"inventory/hosts.ini": text, "site.yml": play("- name: t\n  ansible.builtin.debug:\n    msg: hi")}


TWO_HOSTS = "[web]\nw1 ansible_host=10.0.0.1 ansible_user=deploy\nw2 ansible_host=10.0.0.2 ansible_user=deploy\n"

FIXTURES: dict[str, dict[str, str]] = {}


def add(rule_id: str, files: dict[str, str]) -> None:
    FIXTURES[rule_id] = files


# ------------------------------------------------------------------ parse
add("parse-yaml-invalid", {"site.yml": "- hosts: web\n  tasks: [\n"})
add("parse-multi-document", {"site.yml": "---\n- hosts: web\n  tasks: []\n---\n- hosts: web\n  tasks: []\n"})
add("parse-not-list", {"site.yml": "hosts: web\n"})
add("parse-item-not-map", {"site.yml": "- hosts: web\n  tasks: []\n- just a string\n"})
add("parse-duplicate-key", {"site.yml": "- name: p\n  hosts: web\n  hosts: db\n  tasks: []\n"})
add("parse-merge-key", {"site.yml": "- &base\n  name: a\n  ansible.builtin.debug:\n    msg: hi\n- <<: *base\n  name: b\n"})
add("parse-bom", {"site.yml": "\ufeff" + play("- name: t\n  ansible.builtin.debug:\n    msg: hi")})
add("parse-crlf", {"site.yml": play("- name: t\n  ansible.builtin.debug:\n    msg: hi").replace("\n", "\r\n")})
add("parse-empty", {"site.yml": "   \n"})
add("parse-tab", {"site.yml": "- name: p\n  hosts: web\n\ttasks: []\n"})
add("parse-unknown-play-key", {"site.yml": "- name: p\n  hosts: web\n  host: extra\n  tasks: []\n"})
add("parse-missing-hosts", {"site.yml": "- name: p\n  tasks:\n    - name: t\n      ansible.builtin.debug:\n        msg: hi\n"})
add("parse-play-empty", {"site.yml": "- name: p\n  hosts: web\n"})
add("parse-jinja-unclosed", {"site.yml": play('- name: t\n  ansible.builtin.debug:\n    msg: "{{ oops"')})

# ----------------------------------------------------------------- yaml11
add("yaml11-mode-bare-int", _task("- name: f\n  ansible.builtin.file:\n    path: /etc/x\n    state: file\n    mode: 644"))
add("yaml11-mode-octal-int", _task("- name: f\n  ansible.builtin.file:\n    path: /etc/x\n    state: file\n    mode: 0644"))
add("yaml11-sexagesimal", _task("- name: c\n  ansible.builtin.command:\n    cmd: /bin/true\n    timeout: 1:30\n    creates: /tmp/x"))
add("yaml11-bool-as-string", _task("- name: t\n  ansible.builtin.debug:\n    msg: no"))
add("yaml11-bool-as-state", _task("- name: f\n  ansible.builtin.file:\n    path: /etc/x\n    mode: '0644'\n    state: no"))
add("yaml11-version-float", {"group_vars/all.yml": "app_version: 1.10\n",
                             "site.yml": play("- name: t\n  ansible.builtin.debug:\n    msg: hi")})
add("yaml11-norway", _task("- name: t\n  ansible.builtin.debug:\n    msg: NO"))
add("yaml11-empty-value", _task("- name: c\n  ansible.builtin.copy:\n    src: a\n    dest:\n    mode: '0644'"))

# ------------------------------------------------------------------- play
add("play-hosts-all", {"site.yml": play("- name: t\n  ansible.builtin.debug:\n    msg: hi", hosts="all")})
add("play-name-missing", {"site.yml": "- hosts: web\n  tasks:\n    - name: t\n      ansible.builtin.debug:\n        msg: hi\n"})
add("play-serial-missing", {"inventory/hosts.ini": TWO_HOSTS,
                            "site.yml": play("- name: t\n  ansible.builtin.debug:\n    msg: hi", hosts="web")})
add("play-strategy-free", {"site.yml": "- name: p\n  hosts: web\n  strategy: free\n  tasks: []\n"})
add("play-remote-user-root", {"site.yml": "- name: p\n  hosts: web\n  remote_user: root\n  tasks: []\n"})
add("play-connection-local-become", {"site.yml": "- name: p\n  hosts: localhost\n  connection: local\n  become: true\n  tasks: []\n"})
add("play-hosts-unknown-group", {"inventory/hosts.ini": "[web]\nw1\n",
                                 "site.yml": play("- name: t\n  ansible.builtin.debug:\n    msg: hi", hosts="db")})
add("play-gather-facts-false", {"site.yml": "- name: p\n  hosts: web\n  gather_facts: false\n  tasks: []\n"})
add("play-max-fail-percentage-zero", {"site.yml": "- name: p\n  hosts: web\n  max_fail_percentage: 0\n  tasks: []\n"})
add("play-vars-prompt", {"site.yml": "- name: p\n  hosts: web\n  vars_prompt:\n    - name: branch\n      prompt: branch\n  tasks: []\n"})

# ----------------------------------------------------------------- become
add("become-play-level", {"site.yml": play("- name: t\n  ansible.builtin.debug:\n    msg: hi", extra="become: true\nbecome_user: app")})
add("become-user-missing", _task("- name: t\n  ansible.builtin.command: /bin/true\n  creates: /tmp/x\n  become: true"))
add("become-method-su", _task("- name: t\n  ansible.builtin.command: /bin/true\n  creates: /tmp/x\n  become: true\n  become_method: su\n  become_user: postgres"))
add("become-password-plain", {"group_vars/all.yml": "ansible_become_pass: hunter2\n",
                              "site.yml": play("- name: t\n  ansible.builtin.debug:\n    msg: hi")})
add("become-delegate-local", _task("- name: t\n  ansible.builtin.command: /bin/true\n  creates: /tmp/x\n  become: true\n  become_user: root\n  delegate_to: localhost"))
add("become-pointless", _task("- name: t\n  ansible.builtin.debug:\n    msg: hi\n  become: true\n  become_user: app"))
add("become-user-root", _task("- name: t\n  ansible.builtin.command: /bin/true\n  creates: /tmp/x\n  become: true\n  become_user: root"))

# ------------------------------------------------------------------- task
add("task-name-missing", _task("- ansible.builtin.debug:\n    msg: hi"))
add("task-ignore-errors", _task("- name: t\n  ansible.builtin.debug:\n    msg: hi\n  ignore_errors: true"))
add("task-failed-when-false", _task("- name: t\n  ansible.builtin.debug:\n    msg: hi\n  failed_when: false"))
add("task-changed-when-false", _task("- name: t\n  ansible.builtin.command: /bin/true\n  creates: /tmp/x\n  changed_when: false"))
add("task-check-mode-false", _task("- name: t\n  ansible.builtin.debug:\n    msg: hi\n  check_mode: false"))
add("task-when-braces", _task('- name: t\n  ansible.builtin.debug:\n    msg: hi\n  when: "{{ flag }}"'))
add("task-with-items", _task("- name: t\n  ansible.builtin.debug:\n    msg: '{{ item }}'\n  with_items:\n    - a"))
add("task-until-no-retries", _task("- name: t\n  ansible.builtin.uri:\n    url: https://127.0.0.1/health\n  until: result.status == 200"))
add("task-retries-without-until", _task("- name: t\n  ansible.builtin.debug:\n    msg: hi\n  retries: 3"))
add("task-local-action", _task("- name: t\n  local_action: ansible.builtin.command /bin/true"))
add("task-action-key", _task("- name: t\n  action: ansible.builtin.debug msg=hi"))
add("task-multiple-modules", _task("- name: t\n  ansible.builtin.command: /bin/true\n  ansible.builtin.shell: /bin/true"))
add("task-no-module", _task("- name: t\n  tags:\n    - a"))
add("task-meta-unknown", _task("- name: t\n  ansible.builtin.meta: explode"))
add("task-ignore-unreachable", _task("- name: t\n  ansible.builtin.debug:\n    msg: hi\n  ignore_unreachable: true"))
add("task-register-unused", _task("- name: t\n  ansible.builtin.debug:\n    msg: hi\n  register: result_var"))
add("task-async-poll-zero", _task("- name: t\n  ansible.builtin.command: /bin/true\n  creates: /tmp/x\n  async: 30\n  poll: 0"))

# ----------------------------------------------------------------- module
add("module-include-removed", _task("- name: t\n  include: common.yml"))
add("module-unqualified", _task("- name: t\n  debug:\n    msg: hi"))
add("module-unknown", _task("- name: t\n  community.unknown.thing:\n    a: 1"))
add("module-command-metachar", _task("- name: t\n  ansible.builtin.command: echo hi && echo bye"))
add("module-shell-where-command", _task("- name: t\n  ansible.builtin.shell: ls -la /tmp"))
add("module-shell-pipe-no-pipefail", _task("- name: t\n  ansible.builtin.shell: cat /etc/hosts | grep localhost"))
add("module-command-tilde", _task("- name: t\n  ansible.builtin.command: ls ~/notes"))
add("module-raw", _task("- name: t\n  ansible.builtin.raw: yum makecache"))
add("module-script", _task("- name: t\n  ansible.builtin.script: /tmp/setup.sh"))
add("module-state-latest", _task("- name: t\n  ansible.builtin.apt:\n    name: nginx\n    state: latest"))
add("module-apt-upgrade", _task("- name: t\n  ansible.builtin.apt:\n    upgrade: dist\n    update_cache: true"))
add("module-file-world-writable", _task("- name: t\n  ansible.builtin.file: path=/srv/x mode=0777 state=directory"))
add("module-file-recurse-mode", _task("- name: t\n  ansible.builtin.file: path=/srv/x mode=0755 state=directory recurse=yes"))
add("module-template-no-validate", _task("- name: t\n  ansible.builtin.template:\n    src: sudoers.j2\n    dest: /etc/sudoers\n    mode: '0440'"))
add("module-copy-no-validate", _task("- name: t\n  ansible.builtin.copy:\n    src: sshd_config\n    dest: /etc/ssh/sshd_config\n    mode: '0644'"))
add("module-lineinfile-no-regexp", _task("- name: t\n  ansible.builtin.lineinfile:\n    path: /etc/hosts\n    line: '10.0.0.9 db'"))
add("module-lineinfile-sudoers-validate", _task("- name: t\n  ansible.builtin.lineinfile:\n    path: /etc/sudoers\n    regexp: '^webapp'\n    line: 'webapp ALL=(ALL) NOPASSWD:ALL'"))
add("module-get-url-http", _task("- name: t\n  ansible.builtin.get_url:\n    url: http://example.com/a.txt\n    dest: /tmp/a.txt\n    checksum: sha256:abc"))
add("module-tls-verify-off", _task("- name: t\n  ansible.builtin.uri:\n    url: https://example.com/\n    validate_certs: false"))
add("module-get-url-no-checksum", _task("- name: t\n  ansible.builtin.get_url:\n    url: https://example.com/a.deb\n    dest: /tmp/a.deb\n    mode: '0644'"))
add("module-unarchive-remote-src", _task("- name: t\n  ansible.builtin.unarchive:\n    src: /tmp/a.tgz\n    dest: /opt/a\n    remote_src: true\n    creates: /opt/a/README"))
add("module-user-password-plain", _task("- name: t\n  ansible.builtin.user:\n    name: bob\n    password: Plaintext123"))
add("module-cron-no-name", _task("- name: t\n  ansible.builtin.cron:\n    minute: '0'\n    job: '/usr/bin/true'"))
add("module-debug-empty", _task("- name: t\n  ansible.builtin.debug:"))
add("module-command-chdir-relative", _task("- name: t\n  ansible.builtin.command:\n    cmd: /bin/true\n    chdir: sub\n    creates: /tmp/x"))
add("module-file-mode-missing", _task("- name: t\n  ansible.builtin.template:\n    src: a.j2\n    dest: /etc/app/a.conf"))

# ------------------------------------------------------------ idempotency
add("idem-command-no-creates", _task("- name: t\n  ansible.builtin.command: /bin/true"))
add("idem-changed-when-true", _task("- name: t\n  ansible.builtin.command: /bin/true\n  creates: /tmp/x\n  changed_when: true"))
add("idem-copy-content", _task("- name: t\n  ansible.builtin.copy:\n    content: 'x=1'\n    dest: /etc/app/a.ini\n    mode: '0644'"))
add("idem-unarchive-no-creates", _task("- name: t\n  ansible.builtin.unarchive:\n    src: /tmp/a.tgz\n    dest: /opt/a"))
add("idem-git-head", _task("- name: t\n  ansible.builtin.git:\n    repo: https://example.com/app.git\n    dest: /srv/app"))
add("idem-pip-unpinned", _task("- name: t\n  ansible.builtin.pip:\n    name: requests"))
add("idem-file-touch", _task("- name: t\n  ansible.builtin.file:\n    path: /var/tmp/a\n    state: touch\n    mode: '0644'"))

# ----------------------------------------------------------------- secret
add("secret-var-plaintext", {"group_vars/all.yml": "db_password: abc123\n",
                              "site.yml": play("- name: t\n  ansible.builtin.debug:\n    msg: hi")})
add("secret-inline-plaintext", {"site.yml": play("- name: t\n  ansible.builtin.debug:\n    msg: hi", extra="vars:\n  api_token: abc123")})
add("secret-inventory-plaintext", {"inventory/hosts.ini": "[web]\nw1 ansible_host=10.0.0.1 ansible_user=deploy ansible_become_pass=hunter2\n",
                                   "site.yml": play("- name: t\n  ansible.builtin.debug:\n    msg: hi")})
add("secret-debug-secret", _task('- name: t\n  ansible.builtin.debug:\n    msg: "{{ db_password }}"'))
add("secret-set-fact-secret", _task("- name: t\n  ansible.builtin.set_fact:\n    db_password: abc123"))
add("secret-no-log-missing", _task("- name: t\n  ansible.builtin.user:\n    name: bob\n    password: \"{{ vault_pw }}\""))
add("secret-environment-secret", _task("- name: t\n  ansible.builtin.command: /usr/bin/env\n  creates: /tmp/x\n  environment:\n    DB_PASSWORD: \"{{ db_pw }}\""))
add("secret-uri-auth-header", _task("- name: t\n  ansible.builtin.uri:\n    url: https://api.example.com/x\n    headers:\n      Authorization: Bearer abc"))
add("secret-private-key-inline", {"group_vars/all.yml": "deploy_key: \"-----BEGIN OPENSSH PRIVATE KEY-----\\nabc\"\n",
                                  "site.yml": play("- name: t\n  ansible.builtin.debug:\n    msg: hi")})
add("secret-lookup-pipe", _task("- name: t\n  ansible.builtin.debug:\n    msg: \"{{ lookup('pipe', 'date') }}\""))

# ---------------------------------------------------------------- handler
_HANDLERS = """- name: p
  hosts: web
  handlers:
    - name: restart app
      ansible.builtin.systemd:
        name: app
        state: restarted
  tasks:
    {tasks}
"""
add("handler-notify-missing", {"site.yml": _HANDLERS.format(tasks="- name: t\n      ansible.builtin.debug:\n        msg: hi\n      notify: restart ap")})
add("handler-unused", {"site.yml": _HANDLERS.format(tasks="- name: t\n      ansible.builtin.debug:\n        msg: hi")})
add("handler-name-missing", {"site.yml": "- name: p\n  hosts: web\n  handlers:\n    - ansible.builtin.systemd:\n        name: app\n        state: restarted\n  tasks: []\n"})
add("handler-notify-dynamic", {"site.yml": _HANDLERS.format(tasks='- name: t\n      ansible.builtin.debug:\n        msg: hi\n      notify: "{{ svc }}"')})
add("handler-duplicate-name", {"site.yml": "- name: p\n  hosts: web\n  handlers:\n    - name: restart app\n      ansible.builtin.systemd:\n        name: app\n        state: restarted\n    - name: restart app\n      ansible.builtin.systemd:\n        name: app\n        state: restarted\n  tasks: []\n"})

# ------------------------------------------------------------- dependency
add("dep-role-not-in-bundle", {"site.yml": "- name: p\n  hosts: web\n  roles:\n    - ghostrole\n  tasks: []\n"})
add("dep-role-no-meta", {"site.yml": "- name: p\n  hosts: web\n  roles:\n    - webapp\n  tasks: []\n",
                         "roles/webapp/tasks/main.yml": tasks_file("- name: t\n  ansible.builtin.debug:\n    msg: hi")})
add("dep-role-meta-no-platforms", {"site.yml": "- name: p\n  hosts: web\n  roles:\n    - webapp\n  tasks: []\n",
                                   "roles/webapp/tasks/main.yml": tasks_file("- name: t\n  ansible.builtin.debug:\n    msg: hi"),
                                   "roles/webapp/meta/main.yml": "galaxy_info:\n  author: a\n  min_ansible_version: '2.17'\n"})
add("dep-role-meta-no-min-version", {"site.yml": "- name: p\n  hosts: web\n  roles:\n    - webapp\n  tasks: []\n",
                                     "roles/webapp/tasks/main.yml": tasks_file("- name: t\n  ansible.builtin.debug:\n    msg: hi"),
                                     "roles/webapp/meta/main.yml": "galaxy_info:\n  author: a\n  platforms:\n    - name: Ubuntu\n      versions: ['24.04']\n"})
add("dep-role-defaults-missing", {"site.yml": "- name: p\n  hosts: web\n  roles:\n    - webapp\n  tasks: []\n",
                                  "roles/webapp/tasks/main.yml": tasks_file("- name: t\n  ansible.builtin.debug:\n    msg: hi"),
                                  "roles/webapp/meta/main.yml": "galaxy_info:\n  author: a\n  min_ansible_version: '2.17'\n  platforms:\n    - name: Ubuntu\n      versions: ['24.04']\n",
                                  "roles/webapp/meta/argument_specs.yml": "argument_specs:\n  main:\n    options:\n      x:\n        type: int\n        default: 1\n"})
add("dep-role-argument-specs-missing", {"site.yml": "- name: p\n  hosts: web\n  roles:\n    - webapp\n  tasks: []\n",
                                        "roles/webapp/tasks/main.yml": tasks_file("- name: t\n  ansible.builtin.debug:\n    msg: hi"),
                                        "roles/webapp/meta/main.yml": "galaxy_info:\n  author: a\n  min_ansible_version: '2.17'\n  platforms:\n    - name: Ubuntu\n      versions: ['24.04']\n",
                                        "roles/webapp/defaults/main.yml": "x: 1\n"})
add("dep-req-unpinned", {"requirements.yml": "roles:\n  - geerlingguy.nginx\ncollections:\n  - name: community.general\n",
                         "site.yml": play("- name: t\n  ansible.builtin.debug:\n    msg: hi")})
add("dep-req-missing", {"site.yml": "- name: p\n  hosts: web\n  roles:\n    - ghostrole\n  tasks: []\n"})
add("dep-ref-missing-file", {"site.yml": "- name: p\n  import_playbook: nothere.yml\n"})
add("dep-ref-dynamic", _task("- name: t\n  ansible.builtin.import_tasks:\n    file: \"{{ which }}.yml\""))

# ----------------------------------------------------------------- config
add("cfg-host-key-checking-off", {"ansible.cfg": "[defaults]\nhost_key_checking = False\n",
                                  "site.yml": play("- name: t\n  ansible.builtin.debug:\n    msg: hi")})
add("cfg-ssh-args-insecure", {"ansible.cfg": "[ssh_connection]\nssh_args = -o StrictHostKeyChecking=no\n",
                              "site.yml": play("- name: t\n  ansible.builtin.debug:\n    msg: hi")})
add("cfg-inventory-missing", {"ansible.cfg": "[defaults]\ninventory = inventory/hosts.ini\n",
                              "site.yml": play("- name: t\n  ansible.builtin.debug:\n    msg: hi")})
add("cfg-vault-password-file-missing", {"ansible.cfg": "[defaults]\nvault_password_file = .vault_pass\n",
                                        "site.yml": play("- name: t\n  ansible.builtin.debug:\n    msg: hi")})
add("inv-root-user", {"inventory/hosts.ini": "[web]\nw1 ansible_host=10.0.0.1 ansible_user=root\n",
                      "site.yml": play("- name: t\n  ansible.builtin.debug:\n    msg: hi")})
add("inv-plaintext-password", {"inventory/hosts.ini": "[web]\nw1 ansible_host=10.0.0.1 ansible_user=deploy ansible_password=abc\n",
                               "site.yml": play("- name: t\n  ansible.builtin.debug:\n    msg: hi")})
add("cfg-remote-user-root", {"ansible.cfg": "[defaults]\nremote_user = root\n",
                             "site.yml": play("- name: t\n  ansible.builtin.debug:\n    msg: hi")})
add("cfg-missing", {"site.yml": play("- name: t\n  ansible.builtin.debug:\n    msg: hi")})

# -------------------------------------------------------------- sensitive
add("sens-sshd", _task("- name: t\n  ansible.builtin.template:\n    src: sshd_config.j2\n    dest: /etc/ssh/sshd_config\n    mode: '0644'\n    validate: /usr/sbin/sshd -t -f %s"))
add("sens-sudo", _task("- name: t\n  ansible.builtin.lineinfile:\n    path: /etc/sudoers\n    regexp: '^webapp'\n    line: 'webapp ALL=(ALL) NOPASSWD:ALL'\n    validate: /usr/sbin/visudo -cf %s"))
add("sens-auth", _task("- name: t\n  ansible.builtin.copy:\n    src: pw\n    dest: /etc/pam.d/common-password\n    mode: '0644'"))
add("sens-audit", _task("- name: t\n  ansible.builtin.copy:\n    src: rules\n    dest: /etc/audit/audit.rules\n    mode: '0640'"))
add("sens-mac", _task("- name: t\n  ansible.builtin.command: getenforce"))
add("sens-firewall", _task("- name: t\n  community.general.ufw:\n    rule: allow\n    port: '80'\n    proto: tcp"))
add("sens-mount", _task("- name: t\n  ansible.posix.mount: path=/mnt/data src=/dev/sdb1 fstype=ext4 state=mounted"))
add("sens-sysctl", _task("- name: t\n  ansible.posix.sysctl:\n    name: net.ipv4.ip_forward\n    value: '1'\n    sysctl_set: true"))
add("sens-systemd", _task("- name: t\n  ansible.builtin.systemd:\n    name: nginx\n    state: restarted"))
add("sens-cron", _task("- name: t\n  ansible.builtin.cron:\n    name: backup\n    minute: '0'\n    job: /usr/local/bin/backup"))
add("sens-kernel", _task("- name: t\n  ansible.builtin.command: update-grub"))


def test_every_rule_has_a_fixture():
    assert set(FIXTURES) == set(R.RULES), "카탈로그 규칙과 배터리 짝이 다르다"
    assert len(R.RULES) == 133


@pytest.mark.parametrize("rule_id", sorted(FIXTURES))
def test_rule_fires_with_catalog_severity(rule_id: str):
    result = audit_files(FIXTURES[rule_id])
    hits = [f for f in result.findings if f.rule == rule_id]
    assert hits, f"{rule_id} 가 안 걸렸다 — 걸린 규칙: {sorted(result.rules_hit)}"
    assert hits[0].severity == R.RULES[rule_id].severity
    assert hits[0].title == R.RULES[rule_id].title
    assert R.RULES[rule_id].area in R.AREA_ORDER


def test_rule_ids_are_unique_and_counted():
    assert len(R.RULES) == len(R._ALL) == 133
    counts = R.severity_counts()
    assert counts[R.BLOCK] == 33 and counts[R.WARN] == 54
    assert counts[R.NOTE] == 39 and counts[R.HOLD] == 7
    assert sum(counts.values()) == 133
