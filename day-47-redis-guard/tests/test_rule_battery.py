"""규칙 배터리 — 규칙 133종마다 하나씩 실제로 걸리는 입력을 둔다 (1:1)."""

from __future__ import annotations

import pytest

from helpers import GOOD_HASH, REDIS_HASH, STRONG, STRONG_HASH, audit, clean_conf
from redis_guard.audit import audit_text
from redis_guard.bundle import load_bundle_text
from redis_guard.commands import CommandDB, load_db
from redis_guard.rule_defs import RULES

H = "#" + STRONG_HASH
ACL_BASE = "aclfile u.acl\nport 6379\nbind 127.0.0.1\n"
OFF = "user default off\n"


def a(users: str):
    return ACL_BASE, OFF + users + "\n"


CASES: dict[str, tuple[str, str | None]] = {
    # ---- file
    "file-empty": ("# only comment\n\n", None),
    "file-binary": ("port 6379\x00\nbind 127.0.0.1\n", None),
    "file-unbalanced-quote": ('requirepass "abc\n', None),
    "file-unknown-directive": ("fooobar yes\nport 6379\nbind 127.0.0.1\n", None),
    "file-wrong-arity": ("maxmemory 1gb extra\nport 6379\nbind 127.0.0.1\n", None),
    "file-bad-bool": ("protected-mode maybe\nport 6379\nbind 127.0.0.1\n", None),
    "file-bad-number": ("port 70000\nbind 127.0.0.1\n", None),
    "file-bad-memory": ("maxmemory 1zb\nport 6379\nbind 127.0.0.1\n", None),
    "file-bad-enum": ("loglevel loud\nport 6379\nbind 127.0.0.1\n", None),
    "file-save-invalid": ("save 0 0\nport 6379\nbind 127.0.0.1\n", None),
    "file-bad-filename": ("dbfilename sub/x.rdb\nport 6379\nbind 127.0.0.1\n", None),
    "file-inline-comment": ("maxmemory 1gb # cap\nport 6379\nbind 127.0.0.1\n", None),
    "file-include-unresolved": ("include missing.conf\nport 6379\nbind 127.0.0.1\n", None),
    "file-include-cycle": ("include self.conf\nport 6379\nbind 127.0.0.1\n", None),
    "file-aclfile-and-user": ("aclfile u.acl\nuser app on nopass\nport 6379\nbind 127.0.0.1\n", OFF),
    "file-aclfile-unresolved": ("aclfile nope.acl\nport 6379\nbind 127.0.0.1\n", None),
    "file-user-duplicate": (f"user app on {H} ~a:* -@all +get\nuser app on {H} ~a:* -@all +set\nport 6379\nbind 127.0.0.1\n", None),
    "file-duplicate-directive": ("port 6379\nport 6380\nbind 127.0.0.1\n", None),
    "file-rename-unknown": ("rename-command NOSUCH xyz\nport 6379\nbind 127.0.0.1\n", None),
    "file-rename-collision": ("rename-command CONFIG GET\nport 6379\nbind 127.0.0.1\n", None),
    "file-deprecated-directive": ("list-max-ziplist-entries 512\nport 6379\nbind 127.0.0.1\n", None),
    # ---- net
    "net-bind-wildcard": ("bind 0.0.0.0\nport 6379\nrequirepass " + STRONG + "\n", None),
    "net-bind-wildcard-v6": ("bind ::\nport 6379\nrequirepass " + STRONG + "\n", None),
    "net-bind-missing": ("port 6379\nrequirepass " + STRONG + "\nprotected-mode yes\n", None),
    "net-bind-public": ("bind 10.0.0.5\nport 6379\nrequirepass " + STRONG + "\n", None),
    "net-protected-mode-no": ("protected-mode no\nport 6379\nbind 127.0.0.1\n", None),
    "net-no-listener": ("port 0\nbind 127.0.0.1\n", None),
    "net-port-zero": ("port 0\nunixsocket /run/r.sock\nunixsocketperm 700\nbind 127.0.0.1\n", None),
    "net-unixsocket-world": ("unixsocket /run/r.sock\nunixsocketperm 777\nport 6379\nbind 127.0.0.1\n", None),
    "net-unixsocket-group": ("unixsocket /run/r.sock\nunixsocketperm 770\nport 6379\nbind 127.0.0.1\n", None),
    "net-unixsocket-tmp": ("unixsocket /tmp/r.sock\nunixsocketperm 700\nport 6379\nbind 127.0.0.1\n", None),
    "net-unixsocket-perm-missing": ("unixsocket /run/r.sock\nport 6379\nbind 127.0.0.1\n", None),
    # ---- auth
    "auth-open-remote": ("bind 0.0.0.0\nport 6379\n", None),
    "auth-open-protected-only": ("port 6379\nprotected-mode yes\n", None),
    "auth-default-off-no-login": ("user default off\nport 6379\nbind 127.0.0.1\n", None),
    "auth-requirepass-empty": ('requirepass ""\nport 6379\nbind 127.0.0.1\n', None),
    "auth-requirepass-weak": ("requirepass abc\nport 6379\nbind 127.0.0.1\n", None),
    "auth-requirepass-common": ("requirepass password123\nport 6379\nbind 127.0.0.1\n", None),
    "auth-requirepass-shadowed": ("requirepass " + STRONG + "\nuser default on >" + STRONG + " ~app:* +get\nport 6379\nbind 127.0.0.1\n", None),
    "auth-default-off-with-requirepass": ("requirepass " + STRONG + "\nuser default off\nport 6379\nbind 127.0.0.1\n", None),
    "auth-requirepass-with-aclfile": ("aclfile u.acl\nrequirepass " + STRONG + "\nport 6379\nbind 127.0.0.1\n", OFF),
    "auth-aclfile-default-open": ("aclfile u.acl\nport 6379\nbind 127.0.0.1\n", f"user admin on {H} ~* +@all\n"),
    # ---- danger
    "danger-enable-debug-yes": ("enable-debug-command yes\nport 6379\nbind 127.0.0.1\n", None),
    "danger-enable-debug-local": ("enable-debug-command local\nport 6379\nbind 127.0.0.1\n", None),
    "danger-enable-module-yes": ("enable-module-command yes\nport 6379\nbind 127.0.0.1\n", None),
    "danger-enable-module-local": ("enable-module-command local\nport 6379\nbind 127.0.0.1\n", None),
    "danger-enable-protected-configs-yes": ("enable-protected-configs yes\nport 6379\nbind 127.0.0.1\n", None),
    "danger-enable-protected-configs-local": ("enable-protected-configs local\nport 6379\nbind 127.0.0.1\n", None),
    "danger-default-allcommands-remote": ("bind 0.0.0.0\nrequirepass " + STRONG + "\nport 6379\n", None),
    "danger-lua-time-limit-high": ("lua-time-limit 9000\nport 6379\nbind 127.0.0.1\n", None),
    "danger-proto-max-bulk-len-high": ("proto-max-bulk-len 1gb\nport 6379\nbind 127.0.0.1\n", None),
    "danger-loadmodule-present": ("loadmodule /x/y.so\nport 6379\nbind 127.0.0.1\n", None),
    "danger-dir-unsafe": ("dir /tmp\nport 6379\nbind 127.0.0.1\n", None),
    "danger-maxmemory-zero": ("maxmemory 0\nport 6379\nbind 127.0.0.1\n", None),
    # ---- persist
    "persist-appendfsync-no": ("appendonly yes\nappendfsync no\nport 6379\nbind 127.0.0.1\n", None),
    "persist-appendfsync-always": ("appendonly yes\nappendfsync always\nport 6379\nbind 127.0.0.1\n", None),
    "persist-stop-writes-no": ("stop-writes-on-bgsave-error no\nport 6379\nbind 127.0.0.1\n", None),
    "persist-rdbchecksum-no": ("rdbchecksum no\nport 6379\nbind 127.0.0.1\n", None),
    "persist-rdbcompression-no": ("rdbcompression no\nport 6379\nbind 127.0.0.1\n", None),
    "persist-sanitize-dump-payload-no": ("sanitize-dump-payload no\nport 6379\nbind 127.0.0.1\n", None),
    "persist-aof-rdb-preamble-no": ("appendonly yes\naof-use-rdb-preamble no\nport 6379\nbind 127.0.0.1\n", None),
    "persist-aof-load-truncated-yes": ("appendonly yes\naof-load-truncated yes\nport 6379\nbind 127.0.0.1\n", None),
    "persist-aof-rewrite-off": ("appendonly yes\nauto-aof-rewrite-percentage 0\nport 6379\nbind 127.0.0.1\n", None),
    "persist-no-persistence": ('save ""\nappendonly no\nport 6379\nbind 127.0.0.1\n', None),
    "persist-save-too-frequent": ("save 5 1\nport 6379\nbind 127.0.0.1\n", None),
    "persist-replica-ignore-disk-errors": ("replica-ignore-disk-write-errors yes\nport 6379\nbind 127.0.0.1\n", None),
    # ---- repl
    "repl-replica-read-only-no": ("replica-read-only no\nport 6379\nbind 127.0.0.1\n", None),
    "repl-replicaof-no-masterauth": ("replicaof 10.0.0.2 6379\nport 6379\nbind 127.0.0.1\n", None),
    "repl-masterauth-weak": ("replicaof 10.0.0.2 6379\nmasterauth short\nport 6379\nbind 127.0.0.1\n", None),
    "repl-masteruser-without-masterauth": ("replicaof 10.0.0.2 6379\nmasteruser repl\nport 6379\nbind 127.0.0.1\n", None),
    "repl-replica-priority-zero": ("replica-priority 0\nport 6379\nbind 127.0.0.1\n", None),
    "repl-replicaof-loopback": ("replicaof 127.0.0.1 6379\nmasterauth " + STRONG + "\nport 6379\nbind 127.0.0.1\n", None),
    "repl-replicaof-bad-port": ("replicaof 10.0.0.2 abc\nport 6379\nbind 127.0.0.1\n", None),
    "repl-serve-stale-data-no": ("replica-serve-stale-data no\nport 6379\nbind 127.0.0.1\n", None),
    # ---- tls
    "tls-port-without-cert": ("tls-port 6380\nport 6379\nbind 127.0.0.1\n", None),
    "tls-ca-missing": ("tls-port 6380\ntls-cert-file /c\ntls-key-file /k\nport 6379\nbind 127.0.0.1\n", None),
    "tls-auth-clients-no": ("tls-port 6380\ntls-cert-file /c\ntls-key-file /k\ntls-ca-cert-file /ca\ntls-auth-clients no\nport 6379\nbind 127.0.0.1\n", None),
    "tls-auth-clients-optional": ("tls-port 6380\ntls-cert-file /c\ntls-key-file /k\ntls-ca-cert-file /ca\ntls-auth-clients optional\nport 6379\nbind 127.0.0.1\n", None),
    "tls-protocols-old": ('tls-port 6380\ntls-cert-file /c\ntls-key-file /k\ntls-ca-cert-file /ca\ntls-protocols "TLSv1.2 TLSv1.1"\nport 6379\nbind 127.0.0.1\n', None),
    "tls-ciphers-weak": ('tls-port 6380\ntls-cert-file /c\ntls-key-file /k\ntls-ca-cert-file /ca\ntls-ciphers "ECDHE-RSA-AES256-GCM-SHA384:RC4-SHA"\nport 6379\nbind 127.0.0.1\n', None),
    # ---- cluster
    "cluster-node-timeout-low": ("cluster-enabled yes\ncluster-node-timeout 3000\nport 6379\nbind 127.0.0.1\n", None),
    "cluster-require-full-coverage-no": ("cluster-enabled yes\ncluster-require-full-coverage no\nport 6379\nbind 127.0.0.1\n", None),
    "cluster-allow-reads-when-down-yes": ("cluster-enabled yes\ncluster-allow-reads-when-down yes\nport 6379\nbind 127.0.0.1\n", None),
    # ---- hygiene
    "hyg-daemonize-no-logfile": ('daemonize yes\nlogfile ""\nport 6379\nbind 127.0.0.1\n', None),
    "hyg-logfile-empty": ("port 6379\nbind 127.0.0.1\n", None),
    "hyg-daemonize-no-pidfile": ("daemonize yes\nlogfile /var/log/r.log\nport 6379\nbind 127.0.0.1\n", None),
    "hyg-loglevel-debug": ("loglevel debug\nport 6379\nbind 127.0.0.1\n", None),
    "hyg-loglevel-nothing": ("loglevel nothing\nport 6379\nbind 127.0.0.1\n", None),
    "hyg-slowlog-disabled": ("slowlog-log-slower-than -1\nport 6379\nbind 127.0.0.1\n", None),
    "hyg-slowlog-threshold-high": ("slowlog-log-slower-than 200000\nport 6379\nbind 127.0.0.1\n", None),
    "hyg-latency-monitor-off": ("latency-monitor-threshold 0\nport 6379\nbind 127.0.0.1\n", None),
    "hyg-timeout-zero": ("timeout 0\nport 6379\nbind 127.0.0.1\n", None),
    "hyg-tcp-keepalive-zero": ("tcp-keepalive 0\nport 6379\nbind 127.0.0.1\n", None),
    "hyg-maxclients-high": ("maxclients 20000\nport 6379\nbind 127.0.0.1\n", None),
    # ---- acluser
    "acl-default-nopass": ("port 6379\nbind 127.0.0.1\n", None),
    "acl-user-nopass": a("user u on nopass ~app:* -@all +get"),
    "acl-user-on-no-password": a("user u on ~app:* -@all +get"),
    "acl-user-off": a(f"user u off {H} ~app:* -@all +get"),
    "acl-user-no-commands": a(f"user u on {H} resetchannels"),
    "acl-plaintext-password": a("user u on >shortpw ~app:* -@all +get"),
    "acl-password-short": a("user u on >shortpw ~app:* -@all +get"),
    "acl-password-common": a("user u on >password ~app:* -@all +get"),
    "acl-hash-weak": a(f"user u on {REDIS_HASH} ~app:* -@all +get"),
    "acl-hash-invalid": a("user u on #abcd ~app:* -@all +get"),
    "acl-allkeys": a(f"user u on {H} ~* &app:* -@all +get"),
    "acl-allkeys-readonly": a(f"user u on {H} %R~* resetchannels -@all +get"),
    "acl-allchannels": a(f"user u on {H} ~app:* &* -@all +publish"),
    "acl-allcommands": a(f"user u on {H} ~app:* resetchannels +@all"),
    "acl-admin-equivalent": a(f"user u on {H} ~* resetchannels +@all"),
    "acl-dangerous-allowed": a(f"user u on {H} ~app:* resetchannels -@all +@dangerous"),
    "acl-admin-allowed": a(f"user u on {H} ~app:* resetchannels -@all +@admin"),
    "acl-command-unknown": a(f"user u on {H} ~app:* resetchannels -@all +gett"),
    "acl-category-unknown": a(f"user u on {H} ~app:* resetchannels -@all +@nosuch"),
    "acl-user-token-unknown": a(f"user u on {H} ~app:* resetchannels -@all +get bogus"),
    "acl-selector-unbalanced": a(f"user u on {H} ~app:* resetchannels -@all (+get ~a:*"),
    "acl-pattern-after-allkeys": a(f"user u on {H} ~* ~app:* resetchannels -@all +get"),
    "acl-channel-after-allchannels": a(f"user u on {H} ~app:* &* &x -@all +subscribe"),
    "acl-key-pattern-broad": a(f"user u on {H} ~a* resetchannels -@all +get"),
    "acl-channel-pattern-broad": a(f"user u on {H} ~app:* &a* -@all +subscribe"),
    "acl-commands-without-keys": a(f"user u on {H} resetchannels -@all +get"),
    "acl-pubsub-without-channels": a(f"user u on {H} ~events:* resetchannels -@all +publish"),
    "acl-keyflags-block-commands": a(f"user u on {H} %R~r:* resetchannels -@all +@read +@write"),
    "acl-file-comment-line": (ACL_BASE, OFF + "# comment\n"),
    "acl-file-not-user-line": (ACL_BASE, OFF + "admin on nopass\n"),
    "acl-file-duplicate-user": (ACL_BASE, OFF + f"user app on {H} ~a:* +get\nuser app on {H} ~b:* +set\n"),
    "acl-file-syntax": (ACL_BASE, OFF + 'user q on >"abc\n'),
    "acl-file-empty": (ACL_BASE, ""),
    "acl-selector-broad": a(f"user u on {H} resetchannels -@all (+@all ~*)"),
    "acl-selector-no-commands": a(f"user u on {H} resetchannels -@all (~x:*)"),
    "acl-pubsub-default-allchannels": ("acl-pubsub-default allchannels\nport 6379\nbind 127.0.0.1\n", None),
    "acl-user-empty-name": a(f'user "" on {H} ~x:* -@all +get'),
}

SPECIAL = {"file-unreadable", "file-dataset-missing"}


def run_case(rule_id: str):
    if rule_id == "file-unreadable":
        from redis_guard.audit import audit_paths
        return audit_paths(["/definitely/not/here.conf"])
    if rule_id == "file-dataset-missing":
        return audit_text("port 6379\nbind 127.0.0.1\n", db=CommandDB({}, {}))
    conf_text, acl_text = CASES[rule_id]
    if rule_id == "file-include-cycle":
        return audit(conf_text, include_files={"self.conf": "include self.conf\n"})
    return audit(conf_text, acl_text=acl_text)


def test_every_rule_has_a_battery_case():
    ids = {r.id for r in RULES}
    missing = ids - set(CASES) - SPECIAL
    extra = (set(CASES) | SPECIAL) - ids
    assert not missing, f"배터리 없는 규칙: {sorted(missing)}"
    assert not extra, f"모르는 규칙: {sorted(extra)}"
    assert len(ids) == 133


@pytest.mark.parametrize("rule_id", [r.id for r in RULES], ids=[r.id for r in RULES])
def test_rule_triggers(rule_id: str):
    res = run_case(rule_id)
    hit = {f.rule for f in res.findings}
    assert rule_id in hit, f"{rule_id} 가 안 걸림 — 걸린 것: {sorted(hit)}"
    # 그 규칙의 심각도가 결과 집계에 반영돼야 한다
    from redis_guard.rule_defs import get_rule
    sev = get_rule(rule_id).severity
    assert res.counts[sev] >= 1


def test_clean_after_triggers_nothing():
    res = audit_text(open("examples/after/redis.conf", encoding="utf-8").read(),
                     acl_text=open("examples/after/users.acl", encoding="utf-8").read(),
                     conf_name="redis.conf", acl_name="users.acl")
    assert res.findings == [], [f.rule for f in res.findings]
