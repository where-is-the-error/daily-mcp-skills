"""Ansible 어휘 카탈로그 — 플레이·태스크 키워드, 모듈 이름, 민감 경로, 모듈 능력 표.

이름 목록만 데이터다(2026-12-25, Ansible community documentation 의 `ansible.builtin` 모듈·플레이북
키워드 기준). 값 해석과 규칙은 직접 구현했다.
"""

from __future__ import annotations

from dataclasses import dataclass

# ---------------------------------------------------------------- 플레이·태스크 키워드
PLAY_KEYWORDS = frozenset({
    "any_errors_fatal", "become", "become_exe", "become_flags", "become_method", "become_user",
    "check_mode", "collections", "connection", "debugger", "diff", "environment", "fact_path",
    "force_handlers", "gather_facts", "gather_subset", "gather_timeout", "handlers", "hosts",
    "ignore_errors", "ignore_unreachable", "import_playbook", "max_fail_percentage",
    "module_defaults", "name", "order", "port", "post_tasks", "pre_tasks", "remote_user",
    "roles", "run_once", "serial", "strategy", "tags", "tasks", "throttle", "timeout", "vars",
    "vars_files", "vars_prompt",
})

TASK_KEYWORDS = frozenset({
    "action", "always", "any_errors_fatal", "args", "async", "become", "become_exe",
    "become_flags", "become_method", "become_user", "block", "changed_when", "check_mode",
    "collections", "connection", "debugger", "delay", "delegate_facts", "delegate_to", "diff",
    "environment", "failed_when", "ignore_errors", "ignore_unreachable", "listen", "local_action",
    "loop", "loop_control", "module_defaults", "name", "no_log", "notify", "poll", "port",
    "register", "remote_user", "rescue", "retries", "run_once", "tags", "throttle", "timeout",
    "until", "vars", "when",
})

WITH_KEYWORDS = frozenset({
    "with_items", "with_dict", "with_list", "with_file", "with_fileglob", "with_subelements",
    "with_sequence", "with_together", "with_templates", "with_first_found", "with_indexed_items",
    "with_nested", "with_random_choice", "with_inventory_hostnames", "with_lines", "with_pipe",
    "with_ini", "with_password",
})

ROLE_ENTRY_KEYS = frozenset({"role", "name", "become", "become_user", "become_method", "tags",
                             "when", "vars", "delegate_to", "ignore_errors", "no_log",
                             "check_mode", "public", "environment"})

# 태스크 키워드가 아닌 키 중 모듈로 볼 수 있는 것 — 아래 MODULES 카탈로그로 판단
MODULE_KEY_PREFIXES = ("ansible.builtin.", "ansible.legacy.", "ansible.posix.", "community.general.",
                       "community.crypto.", "community.docker.", "community.mysql.",
                       "community.postgresql.", "community.rabbitmq.", "community.zabbix.",
                       "kubernetes.core.", "amazon.aws.", "google.cloud.", "containers.podman.",
                       "community.hashi_vault.", "community.aws.", "ansible.windows.",
                       "community.windows.", "awx.awx.", "redhat.rhel_system_roles.",
                       "ansible.utils.", "community.libvirt.", "community.routeros.",
                       "community.vmware.", "community.elastic.", "community.mongodb.",
                       "community.grafana.", "community.proxysql.", "community.icinga.")

# ---------------------------------------------------------------- 모듈 카탈로그
# (short, collection, group) — group 은 규칙이 쓰는 거친 분류
_BUILTIN: list[tuple[str, str]] = [
    ("add_host", "meta"), ("apt", "package"), ("apt_key", "package"), ("apt_repository", "package"),
    ("assemble", "file"), ("assert", "meta"), ("async_status", "meta"), ("blockinfile", "file"),
    ("command", "command"), ("copy", "file"), ("cron", "cron"), ("debconf", "package"),
    ("debug", "meta"), ("dnf", "package"), ("dnf5", "package"), ("dpkg_selections", "package"),
    ("expect", "command"), ("fail", "meta"), ("fetch", "file"), ("file", "file"), ("find", "meta"),
    ("get_url", "network"), ("getent", "meta"), ("git", "scm"), ("group", "user"),
    ("hostname", "system"), ("import_playbook", "meta"), ("import_role", "meta"),
    ("import_tasks", "meta"), ("include_role", "meta"), ("include_tasks", "meta"),
    ("include_vars", "meta"), ("iptables", "firewall"), ("known_hosts", "ssh"),
    ("lineinfile", "file"), ("meta", "meta"), ("mount", "mount"), ("npm", "package"),
    ("package", "package"), ("package_facts", "package"), ("pause", "meta"), ("ping", "meta"),
    ("pip", "package"), ("raw", "command"), ("reboot", "system"), ("replace", "file"),
    ("script", "command"), ("service", "service"), ("service_facts", "meta"), ("set_fact", "meta"),
    ("set_stats", "meta"), ("setup", "meta"), ("shell", "command"), ("slurp", "meta"),
    ("stat", "meta"), ("subversion", "scm"), ("systemd", "service"), ("systemd_service", "service"),
    ("sysvinit", "service"), ("tempfile", "file"), ("template", "file"), ("unarchive", "file"),
    ("uri", "network"), ("user", "user"), ("wait_for", "network"),
    ("wait_for_connection", "meta"), ("yum", "package"), ("yum_repository", "package"),
    ("group_by", "meta"), ("include", "meta"),
]

_COLLECTION: list[tuple[str, str]] = [
    # community.general
    ("community.general.ufw", "firewall"), ("community.general.firewalld", "firewall"),
    ("community.general.ini_file", "file"), ("community.general.pamd", "auth"),
    ("community.general.sefcontext", "mac"), ("community.general.sudoers", "sudo"),
    ("community.general.timezone", "system"), ("community.general.modprobe", "sysctl"),
    ("community.general.htpasswd", "auth"), ("community.general.archive", "file"),
    ("community.general.git_config", "scm"), ("community.general.pacman", "package"),
    ("community.general.apk", "package"), ("community.general.zypper", "package"),
    ("community.general.xattr", "file"), ("community.general.ini_file", "file"),
    ("community.general.ssh_config", "ssh"), ("community.general.ssh_keygen", "ssh"),
    ("community.general.locale_gen", "system"), ("community.general.hostname", "system"),
    ("community.general.make", "command"), ("community.general.consul", "service"),
    ("community.general.cronvar", "cron"), ("community.general.cron_helpers", "cron"),
    ("community.general.haproxy", "service"), ("community.general.nagios", "monitoring"),
    ("community.general.seboolean", "mac"), ("community.general.sudoers", "sudo"),
    # ansible.posix
    ("ansible.posix.sysctl", "sysctl"), ("ansible.posix.authorized_key", "ssh"),
    ("ansible.posix.firewalld", "firewall"), ("ansible.posix.selinux", "mac"),
    ("ansible.posix.mount", "mount"), ("ansible.posix.synchronize", "file"),
    ("ansible.posix.at", "cron"), ("ansible.posix.acl", "file"),
    ("ansible.posix.seboolean", "mac"),
    # community.crypto
    ("community.crypto.openssl_privatekey", "crypto"),
    ("community.crypto.openssl_csr", "crypto"),
    ("community.crypto.openssl_certificate", "crypto"),
    ("community.crypto.x509_certificate", "crypto"),
    ("community.crypto.get_certificate", "crypto"),
    ("community.crypto.openssh_keypair", "ssh"),
    ("community.crypto.openssl_privatekey_info", "crypto"),
    ("community.crypto.openssl_publickey", "crypto"),
    # docker / podman / k8s
    ("community.docker.docker_container", "container"),
    ("community.docker.docker_image", "container"),
    ("community.docker.docker_compose_v2", "container"),
    ("community.docker.docker_network", "container"),
    ("community.docker.docker_volume", "container"),
    ("containers.podman.podman_container", "container"),
    ("kubernetes.core.k8s", "container"),
    ("kubernetes.core.helm", "container"),
    # db
    ("community.mysql.mysql_user", "db"), ("community.mysql.mysql_db", "db"),
    ("community.mysql.mysql_query", "db"),
    ("community.postgresql.postgresql_user", "db"),
    ("community.postgresql.postgresql_db", "db"),
    ("community.postgresql.postgresql_query", "db"),
    # cloud
    ("amazon.aws.ec2_instance", "cloud"), ("amazon.aws.s3_object", "cloud"),
    ("amazon.aws.s3_bucket", "cloud"), ("amazon.aws.iam_role", "cloud"),
    ("google.cloud.gcp_compute_instance", "cloud"), ("azure.azcollection.azure_rm_virtualmachine", "cloud"),
]

_GROUPS: dict[str, str] = {short: group for short, group in _BUILTIN}
_BUILTIN_SHORT = frozenset(_GROUPS)
_FQCN: dict[str, tuple[str, str]] = {f"ansible.builtin.{s}": (s, g) for s, g in _GROUPS.items()}
_OTHER_SHORT: dict[str, str] = {}
for _name, _group in _COLLECTION:
    _collection, _, _short = _name.rpartition(".")
    _FQCN[_name] = (_short, _group)
    _OTHER_SHORT.setdefault(_short, _name)

# 짧은 이름이 ansible.builtin 이 아닌 컬렉션에만 있는 모듈
LEGACY_ONLY_SHORT = frozenset(set(_OTHER_SHORT) - _BUILTIN_SHORT)

# 컬렉션 이름만 앞에 있으면 카탈로그 밖이어도 '구조는 읽을 수 있는' 모듈 — 옵션은 여전히 판단하지 않음
KNOWN_COLLECTIONS = frozenset({
    "ansible.builtin", "ansible.posix", "ansible.utils", "ansible.windows", "ansible.legacy",
    "community.general", "community.crypto", "community.docker", "community.mysql",
    "community.postgresql", "community.rabbitmq", "community.zabbix", "community.general",
    "community.hashi_vault", "community.aws", "community.windows", "community.libvirt",
    "community.routeros", "community.vmware", "community.elastic", "community.mongodb",
    "community.grafana", "community.proxysql", "community.icinga", "kubernetes.core",
    "amazon.aws", "google.cloud", "azure.azcollection", "containers.podman", "awx.awx",
    "redhat.rhel_system_roles",
})

COMMAND_FAMILY = frozenset({"command", "shell", "raw", "script"})
PACKAGE_MODULES = frozenset({"apt", "yum", "dnf", "dnf5", "package", "apk", "zypper", "pacman",
                             "pkgng", "homebrew"})
NO_ROOT_MODULES = frozenset({
    "debug", "assert", "set_fact", "set_stats", "stat", "slurp", "uri", "wait_for",
    "wait_for_connection", "setup", "pause", "meta", "include_tasks", "import_tasks",
    "include_role", "import_role", "include_vars", "add_host", "find", "fail", "ping",
    "getent", "package_facts", "service_facts", "import_playbook",
})
VALIDATE_CAPABLE = frozenset({"template", "copy", "lineinfile"})
PASSWORD_ARG_MODULES = frozenset({"user", "mysql_user", "postgresql_user", "htpasswd", "mysql_query"})
SECRET_ARG_KEYS = frozenset({
    "password", "passwd", "pass", "secret", "token", "api_key", "apikey", "access_key",
    "secret_key", "private_key", "client_secret", "auth_token", "bearer_token", "vault_password",
    "become_pass", "login_password", "ssh_key", "key_data", "authorization", "bot_token",
    "webhook_url", "dsn", "connection_string", "credentials",
})
STRING_ARG_KEYS = frozenset({
    "name", "user", "group", "owner", "path", "dest", "src", "host", "hostname", "shell",
    "comment", "url", "repo", "key", "value", "line", "regexp", "replace", "msg", "var",
    "service", "state", "mode", "version", "state", "pkg", "package", "cron_file", "minute",
    "hour", "job", "username", "database", "db", "bucket", "region", "project", "namespace",
})
REQUIRED_ISH_ARGS = frozenset({
    "dest", "path", "name", "src", "state", "url", "repo", "cmd", "msg", "var", "file", "regexp",
    "line", "key", "value", "hostname", "user", "group", "mode",
})

_SECRET_NAME_RE = None  # audit.py 가 컴파일

# ---------------------------------------------------------------- 민감 경로
# (카테고리 키, 규칙 id, 한국어 이름, 정규식)
SENSITIVE_AREAS: list[tuple[str, str, str, str]] = [
    ("sshd", "sens-sshd", "SSH 설정", r"sshd?_config|/etc/ssh(?:/|\b)|authorized_keys|ssh_host_[a-z0-9_]*_key|openssh-server|ssh\.service"),
    ("sudo", "sens-sudo", "sudo 권한", r"sudoers|/etc/sudo\.conf"),
    ("auth", "sens-auth", "인증·계정", r"/etc/pam\.d|/etc/shadow|/etc/passwd|/etc/group|/etc/gshadow|login\.defs|pam_|htpasswd|/etc/security/"),
    ("audit", "sens-audit", "감사", r"auditd|audit\.rules|/etc/audit|seccomp|auditctl"),
    ("mac", "sens-mac", "SELinux·AppArmor", r"selinux|setenforce|getenforce|semanage|restorecon|apparmor|aa-status|aa-enforce|aa-complain|aa-teardown"),
    ("firewall", "sens-firewall", "방화벽", r"\bufw\b|firewalld|iptables|ip6tables|nftables|\bnft\b"),
    ("mount", "sens-mount", "마운트·디스크", r"fstab|/etc/mtab|\bmount\b|\bumount\b|mkfs\.|parted|lsblk|swapfile|/etc/crypttab"),
    ("sysctl", "sens-sysctl", "커널 파라미터", r"sysctl|/proc/sys|/etc/modprobe|modprobe|blacklist\.conf"),
    ("systemd", "sens-systemd", "서비스·유닛", r"systemctl|systemd|\.service\b|/etc/systemd|daemon-reload|journald|tmpfiles"),
    ("cron", "sens-cron", "예약 작업", r"\bcron\b|crontab|cron\.d|/etc/cron|\bcronvar\b|systemd-timer|\.timer\b"),
    ("kernel", "sens-kernel", "커널·부트", r"\binsmod\b|\brmmod\b|/boot/|grub|initramfs|dracut|update-initramfs|kexec|sysrq"),
]

# validate 를 갖춰야 하는 민감 설정 대상 — (대상 정규식, 한국어, validate 명령)
VALIDATE_TARGETS: list[tuple[str, str, str]] = [
    (r"sudoers(?:\.d|/|$)|/etc/sudo\.conf", "sudoers", "/usr/sbin/visudo -cf %s"),
    (r"sshd?_config(?:\.d|/|$)", "sshd_config", "/usr/sbin/sshd -t -f %s"),
]

# 검증 루프가 발견해야 할 저장소 도구 표시
REPO_TOOL_SIGNS = {
    "molecule": ("molecule",),
    "tox": ("tox.ini",),
    "ansible-lint": (".ansible-lint", ".ansible-lint.yml"),
    "make": ("Makefile", "makefile"),
    "github-actions": (".github/workflows/",),
    "kitchen": (".kitchen.yml",),
    "requirements-test": ("requirements-test.txt", "test-requirements.txt", "requirements-dev.txt"),
}


@dataclass(frozen=True)
class ModuleInfo:
    name: str          # 입력 그대로
    fqcn: str | None   # 알면 정식 이름
    short: str
    group: str
    known: bool        # 카탈로그에 있는가


def resolve_module(name: str) -> ModuleInfo:
    """모듈 이름 하나를 카탈로그에 맞춰 해석한다. 모르면 known=False."""
    if name in _FQCN:
        short, group = _FQCN[name]
        return ModuleInfo(name, name, short, group, True)
    if name in _BUILTIN_SHORT:
        return ModuleInfo(name, f"ansible.builtin.{name}", name, _GROUPS[name], True)
    if name in _OTHER_SHORT:
        fqcn = _OTHER_SHORT[name]
        short, group = _FQCN[fqcn]
        return ModuleInfo(name, fqcn, short, group, True)
    short = name.rpartition(".")[2] if "." in name else name
    return ModuleInfo(name, None, short, "unknown", False)


def is_fqcn(name: str) -> bool:
    return "." in name


def collection_of(name: str) -> str | None:
    if "." not in name:
        return None
    parts = name.split(".")
    if len(parts) < 3:
        return None
    return ".".join(parts[:-1])


def is_known_collection(name: str) -> bool:
    col = collection_of(name)
    return col in KNOWN_COLLECTIONS if col else False


def catalog_lines() -> list[str]:
    builtin = sorted(_BUILTIN_SHORT)
    other = sorted(f"{fqcn}" for fqcn in _FQCN if not fqcn.startswith("ansible.builtin."))
    out = [f"# ansible.builtin 모듈 {len(builtin)}개", ", ".join(builtin), "",
           f"# 그 밖의 컬렉션 모듈 {len(other)}개", ", ".join(other), "",
           f"# 플레이 키워드 {len(PLAY_KEYWORDS)}개", ", ".join(sorted(PLAY_KEYWORDS)), "",
           f"# 태스크 키워드 {len(TASK_KEYWORDS)}개", ", ".join(sorted(TASK_KEYWORDS)), "",
           "# 민감 경로 카테고리", ", ".join(f"{ko}({key})" for key, _, ko, _ in SENSITIVE_AREAS)]
    return out


def module_count() -> int:
    return len(_FQCN)


def task_keywords() -> frozenset[str]:
    return TASK_KEYWORDS | WITH_KEYWORDS


def play_keywords() -> frozenset[str]:
    return PLAY_KEYWORDS
