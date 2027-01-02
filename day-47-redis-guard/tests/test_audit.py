from __future__ import annotations

import pytest

from helpers import (AFTER_ACL, AFTER_CONF, AFTER_DIR, BEFORE_ACL, BEFORE_CONF, BEFORE_DIR, GOOD_HASH,
                     REDIS_HASH, STRONG, STRONG_HASH, audit, clean_conf, rules)
from redis_guard.audit import (AuditResult, Finding, audit_bundle, audit_paths, audit_text, compare_audits,
                               summarize)
from redis_guard.bundle import load_bundle_text
from redis_guard.commands import CommandDB, load_db
from redis_guard.rule_defs import RULE_COUNT, RULES, count_by_area, count_by_severity, get_rule

DB = load_db()
H = "#" + STRONG_HASH
ACL_OFF = "user default off\n"
ACL_CLEAN = ("user default off\n"
             f"user app on {H} resetchannels -@all +@read +@write -@dangerous -@admin ~app:* &app:events:*\n")


def clean(acl=ACL_CLEAN, **overrides):
    return audit(clean_conf(**overrides), acl_text=acl)


def test_rule_catalog_counts_are_consistent():
    assert RULE_COUNT == len(RULES) == len({r.id for r in RULES})
    sev = count_by_severity()
    area = count_by_area()
    assert sum(sev.values()) == RULE_COUNT == sum(area.values())
    assert set(sev) == {"block", "warn", "note", "hold"}
    assert set(area) == {"file", "net", "auth", "danger", "persist", "repl", "tls", "cluster", "hygiene", "acluser"}
    for r in RULES:
        assert get_rule(r.id) is r and r.title and r.looks


def test_summarize_score_and_verdict_math():
    def f(sev):
        r = get_rule({"block": "file-binary", "warn": "file-empty", "note": "hyg-timeout-zero",
                      "hold": "file-unreadable"}[sev])
        return Finding(r.id, r.area, r.severity, r.title, "x")
    assert summarize([]) == {"score": 100, "verdict": "pass", "counts": {"block": 0, "warn": 0, "note": 0, "hold": 0}, "area_counts": {a: 0 for a in summarize([])["area_counts"]}}
    s = summarize([f("warn"), f("warn"), f("warn")])
    assert s["score"] == 76 and s["verdict"] == "warn"
    s = summarize([f("block"), f("warn")])
    assert s["score"] == 67 and s["verdict"] == "hold"
    s = summarize([f("block")] * 5)
    assert s["score"] == 0 and s["verdict"] == "hold"
    s = summarize([f("hold"), f("note")])
    assert s["score"] == 100 and s["verdict"] == "hold"
    s = summarize([f("note")] * 10)
    assert s["score"] == 100 and s["verdict"] == "pass"


def test_clean_config_with_closed_default_passes():
    res = clean()
    assert res.verdict == "pass" and res.score == 100 and res.findings == []


def test_clean_without_acl_has_default_nopass_warn_only():
    res = audit(clean_conf())
    assert res.verdict == "warn"
    assert {f.rule for f in res.findings} == {"acl-default-nopass"}


def test_auth_open_remote_vs_protected_only_vs_loopback():
    remote = audit("bind 0.0.0.0\nport 6379\nprotected-mode yes\n")
    assert "auth-open-remote" in rules(remote) and remote.counts["block"] >= 1
    protected = audit("port 6379\nprotected-mode yes\n")
    assert "auth-open-protected-only" in rules(protected) and "auth-open-remote" not in rules(protected)
    no_protect = audit("port 6379\nprotected-mode no\n")
    assert "auth-open-remote" in rules(no_protect)
    loop = audit("bind 127.0.0.1\nport 6379\n")
    assert "auth-open-remote" not in rules(loop) and "auth-open-protected-only" not in rules(loop)
    auth = audit("bind 0.0.0.0\nport 6379\nrequirepass " + STRONG + "\n")
    assert "auth-open-remote" not in rules(auth) and "danger-default-allcommands-remote" in rules(auth)


def test_auth_requirepass_families():
    assert "auth-requirepass-empty" in rules(audit("requirepass \"\"\nport 6379\nbind 127.0.0.1\n"))
    weak = audit("requirepass password123\nport 6379\nbind 127.0.0.1\n")
    assert {"auth-requirepass-weak", "auth-requirepass-common"} <= rules(weak)
    strong = audit("requirepass " + STRONG + "\nport 6379\nbind 127.0.0.1\n")
    assert not ({"auth-requirepass-weak", "auth-requirepass-common", "auth-requirepass-empty"} & rules(strong))
    shadow = audit("requirepass " + STRONG + "\nuser default on >" + STRONG + " ~app:* +get\nport 6379\nbind 127.0.0.1\n")
    assert "auth-requirepass-shadowed" in rules(shadow)
    off = audit("requirepass " + STRONG + "\nuser default off\nport 6379\nbind 127.0.0.1\n")
    assert "auth-default-off-with-requirepass" in rules(off)
    assert "auth-default-off-no-login" in rules(off)
    withacl = audit("aclfile u.acl\nrequirepass " + STRONG + "\nport 6379\nbind 127.0.0.1\n", acl_text=ACL_OFF)
    assert "auth-requirepass-with-aclfile" in rules(withacl)


def test_auth_aclfile_default_open_and_closed():
    open_res = audit("aclfile u.acl\nport 6379\nbind 127.0.0.1\n",
                     acl_text=f"user admin on {H} ~* +@all\n")
    assert "auth-aclfile-default-open" in rules(open_res)
    closed = audit("aclfile u.acl\nport 6379\nbind 127.0.0.1\n",
                   acl_text=f"user default off\nuser admin on {H} ~* +@all\n")
    assert "auth-aclfile-default-open" not in rules(closed)
    empty = audit("aclfile u.acl\nport 6379\nbind 127.0.0.1\n", acl_text="")
    assert {"auth-aclfile-default-open", "acl-file-empty"} <= rules(empty)


def test_auth_default_off_no_login_vs_enabled_user():
    none = audit("user default off\nport 6379\nbind 127.0.0.1\n")
    assert "auth-default-off-no-login" in rules(none)
    someone = audit("user default off\nuser app on " + H + " ~app:* -@all +get\nport 6379\nbind 127.0.0.1\n")
    assert "auth-default-off-no-login" not in rules(someone)
    nopw = audit("user default off\nuser app on nopass ~app:* -@all +get\nport 6379\nbind 127.0.0.1\n")
    assert "auth-default-off-no-login" not in rules(nopw)   # nopass 사용자는 로그인이 된다


def test_net_bind_rule_family():
    assert "net-bind-wildcard" in rules(audit("bind 0.0.0.0\nport 6379\nprotected-mode no\n"))
    assert "net-bind-wildcard" in rules(audit("bind *\nport 6379\nprotected-mode no\n"))
    assert "net-bind-wildcard-v6" in rules(audit("bind ::\nport 6379\nprotected-mode no\n"))
    assert "net-bind-wildcard-v6" not in rules(audit("bind 127.0.0.1 -::*\nport 6379\n"))
    assert "net-bind-missing" in rules(audit("port 6379\nrequirepass " + STRONG + "\n"))
    assert "net-bind-public" in rules(audit("bind 10.0.0.5\nport 6379\nrequirepass " + STRONG + "\n"))
    assert "net-protected-mode-no" in rules(audit("bind 127.0.0.1\nprotected-mode no\nport 6379\n"))


def test_net_listener_and_unixsocket_family():
    none = audit("port 0\nbind 127.0.0.1\n")
    assert "net-no-listener" in rules(none)
    tls = audit("port 0\ntls-port 6380\ntls-cert-file /c\ntls-key-file /k\ntls-ca-cert-file /ca\nbind 127.0.0.1\n")
    assert "net-port-zero" in rules(tls) and "net-no-listener" not in rules(tls)
    sock = audit("port 0\nunixsocket /run/r.sock\nunixsocketperm 700\nbind 127.0.0.1\n")
    assert "net-no-listener" not in rules(sock) and "net-port-zero" in rules(sock)
    world = audit("unixsocket /run/r.sock\nunixsocketperm 777\nport 6379\nbind 127.0.0.1\n")
    assert "net-unixsocket-world" in rules(world)
    group = audit("unixsocket /run/r.sock\nunixsocketperm 770\nport 6379\nbind 127.0.0.1\n")
    assert "net-unixsocket-group" in rules(group) and "net-unixsocket-world" not in rules(group)
    noperm = audit("unixsocket /run/r.sock\nport 6379\nbind 127.0.0.1\n")
    assert "net-unixsocket-perm-missing" in rules(noperm)
    tmp = audit("unixsocket /tmp/r.sock\nunixsocketperm 700\nport 6379\nbind 127.0.0.1\n")
    assert "net-unixsocket-tmp" in rules(tmp)


def test_danger_families():
    for name, yes, local in (
        ("enable-debug-command", "danger-enable-debug-yes", "danger-enable-debug-local"),
        ("enable-module-command", "danger-enable-module-yes", "danger-enable-module-local"),
        ("enable-protected-configs", "danger-enable-protected-configs-yes", "danger-enable-protected-configs-local"),
    ):
        assert yes in rules(audit(f"{name} yes\nport 6379\nbind 127.0.0.1\n"))
        assert local in rules(audit(f"{name} local\nport 6379\nbind 127.0.0.1\n"))
        assert yes not in rules(audit(f"{name} no\nport 6379\nbind 127.0.0.1\n"))
    assert "danger-lua-time-limit-high" in rules(audit("lua-time-limit 5001\nport 6379\nbind 127.0.0.1\n"))
    assert "danger-lua-time-limit-high" not in rules(audit("lua-time-limit 5000\nport 6379\nbind 127.0.0.1\n"))
    assert "danger-proto-max-bulk-len-high" in rules(audit("proto-max-bulk-len 600mb\nport 6379\nbind 127.0.0.1\n"))
    assert "danger-loadmodule-present" in rules(audit("loadmodule /x/y.so\nport 6379\nbind 127.0.0.1\n"))
    assert "danger-dir-unsafe" in rules(audit("dir /tmp\nport 6379\nbind 127.0.0.1\n"))
    assert "danger-dir-unsafe" in rules(audit("dir /\nport 6379\nbind 127.0.0.1\n"))
    assert "danger-dir-unsafe" not in rules(audit("dir /var/lib/redis\nport 6379\nbind 127.0.0.1\n"))
    assert "danger-maxmemory-zero" in rules(audit("maxmemory 0\nport 6379\nbind 127.0.0.1\n"))
    assert "danger-maxmemory-zero" not in rules(audit("maxmemory 64mb\nport 6379\nbind 127.0.0.1\n"))


def test_persist_families():
    assert "persist-appendfsync-no" in rules(audit("appendonly yes\nappendfsync no\nport 6379\nbind 127.0.0.1\n"))
    assert "persist-appendfsync-always" in rules(audit("appendonly yes\nappendfsync always\nport 6379\nbind 127.0.0.1\n"))
    assert "persist-appendfsync-no" not in rules(audit("appendonly no\nappendfsync no\nport 6379\nbind 127.0.0.1\n"))
    assert "persist-aof-rewrite-off" in rules(audit("appendonly yes\nauto-aof-rewrite-percentage 0\nport 6379\nbind 127.0.0.1\n"))
    assert "persist-aof-rdb-preamble-no" in rules(audit("appendonly yes\naof-use-rdb-preamble no\nport 6379\nbind 127.0.0.1\n"))
    assert "persist-aof-load-truncated-yes" in rules(audit("appendonly yes\naof-load-truncated yes\nport 6379\nbind 127.0.0.1\n"))
    assert "persist-aof-load-truncated-yes" not in rules(audit("appendonly no\naof-load-truncated yes\nport 6379\nbind 127.0.0.1\n"))
    assert "persist-stop-writes-no" in rules(audit("stop-writes-on-bgsave-error no\nport 6379\nbind 127.0.0.1\n"))
    assert "persist-rdbchecksum-no" in rules(audit("rdbchecksum no\nport 6379\nbind 127.0.0.1\n"))
    assert "persist-rdbcompression-no" in rules(audit("rdbcompression no\nport 6379\nbind 127.0.0.1\n"))
    assert "persist-sanitize-dump-payload-no" in rules(audit("sanitize-dump-payload no\nport 6379\nbind 127.0.0.1\n"))
    assert "persist-sanitize-dump-payload-no" not in rules(audit("sanitize-dump-payload yes\nport 6379\nbind 127.0.0.1\n"))
    assert "persist-replica-ignore-disk-errors" in rules(audit("replica-ignore-disk-write-errors yes\nport 6379\nbind 127.0.0.1\n"))
    assert "persist-save-too-frequent" in rules(audit("save 5 1\nport 6379\nbind 127.0.0.1\n"))
    np = audit('save ""\nappendonly no\nport 6379\nbind 127.0.0.1\n')
    assert "persist-no-persistence" in rules(np)
    assert "persist-no-persistence" not in rules(audit("appendonly yes\nport 6379\nbind 127.0.0.1\n"))


def test_repl_families():
    r = audit("replicaof 10.0.0.2 6379\nport 6379\nbind 127.0.0.1\n")
    assert "repl-replicaof-no-masterauth" in rules(r)
    r = audit("replicaof 10.0.0.2 6379\nmasterauth short\nport 6379\nbind 127.0.0.1\n")
    assert "repl-masterauth-weak" in rules(r)
    r = audit("replicaof 10.0.0.2 6379\nmasteruser repl\nport 6379\nbind 127.0.0.1\n")
    assert "repl-masteruser-without-masterauth" in rules(r)
    r = audit("replicaof 127.0.0.1 6379\nmasterauth " + STRONG + "\nport 6379\nbind 127.0.0.1\n")
    assert "repl-replicaof-loopback" in rules(r) and "repl-replicaof-no-masterauth" not in rules(r)
    assert "repl-replica-read-only-no" in rules(audit("replica-read-only no\nport 6379\nbind 127.0.0.1\n"))
    assert "repl-replica-priority-zero" in rules(audit("replica-priority 0\nport 6379\nbind 127.0.0.1\n"))
    assert "repl-serve-stale-data-no" in rules(audit("replica-serve-stale-data no\nport 6379\nbind 127.0.0.1\n"))
    assert "repl-replicaof-bad-port" in rules(audit("replicaof 10.0.0.2 abc\nport 6379\nbind 127.0.0.1\n"))


def test_tls_families():
    base = "bind 127.0.0.1\nport 6379\n"
    assert "tls-port-without-cert" in rules(audit("tls-port 6380\n" + base))
    assert "tls-ca-missing" in rules(audit("tls-port 6380\ntls-cert-file /c\ntls-key-file /k\n" + base))
    ok = "tls-port 6380\ntls-cert-file /c\ntls-key-file /k\ntls-ca-cert-file /ca\n" + base
    assert "tls-ca-missing" not in rules(audit(ok))
    assert "tls-auth-clients-no" in rules(audit(ok + "tls-auth-clients no\n"))
    assert "tls-auth-clients-optional" in rules(audit(ok + "tls-auth-clients optional\n"))
    assert "tls-protocols-old" in rules(audit(ok + 'tls-protocols "TLSv1.2 TLSv1.1"\n'))
    assert "tls-protocols-old" not in rules(audit(ok + 'tls-protocols "TLSv1.2 TLSv1.3"\n'))
    assert "tls-ciphers-weak" in rules(audit(ok + 'tls-ciphers "ECDHE-RSA-AES256-GCM-SHA384:RC4-SHA"\n'))
    assert "tls-ciphers-weak" not in rules(audit(ok + 'tls-ciphers "ECDHE-RSA-AES256-GCM-SHA384"\n'))
    # tls-port 가 없으면 tls-* 규칙은 조용하다
    assert not ({"tls-auth-clients-no", "tls-protocols-old"} & rules(audit("tls-auth-clients no\ntls-protocols TLSv1\n" + base)))


def test_cluster_families():
    base = "cluster-enabled yes\nport 6379\nbind 127.0.0.1\n"
    assert "cluster-node-timeout-low" in rules(audit(base + "cluster-node-timeout 3000\n"))
    assert "cluster-require-full-coverage-no" in rules(audit(base + "cluster-require-full-coverage no\n"))
    assert "cluster-allow-reads-when-down-yes" in rules(audit(base + "cluster-allow-reads-when-down yes\n"))
    off = audit("cluster-require-full-coverage no\ncluster-allow-reads-when-down yes\nport 6379\nbind 127.0.0.1\n")
    assert not ({"cluster-require-full-coverage-no", "cluster-allow-reads-when-down-yes"} & rules(off))


def test_hygiene_families():
    assert "hyg-daemonize-no-logfile" in rules(audit('daemonize yes\nlogfile ""\nport 6379\nbind 127.0.0.1\n'))
    assert "hyg-logfile-empty" in rules(audit("port 6379\nbind 127.0.0.1\n"))
    assert "hyg-daemonize-no-pidfile" in rules(audit("daemonize yes\nlogfile /var/log/r.log\nport 6379\nbind 127.0.0.1\n"))
    assert "hyg-loglevel-debug" in rules(audit("loglevel debug\nport 6379\nbind 127.0.0.1\n"))
    assert "hyg-loglevel-nothing" in rules(audit("loglevel nothing\nport 6379\nbind 127.0.0.1\n"))
    assert "hyg-slowlog-disabled" in rules(audit("slowlog-log-slower-than -1\nport 6379\nbind 127.0.0.1\n"))
    assert "hyg-slowlog-threshold-high" in rules(audit("slowlog-log-slower-than 200000\nport 6379\nbind 127.0.0.1\n"))
    assert "hyg-latency-monitor-off" in rules(audit("latency-monitor-threshold 0\nport 6379\nbind 127.0.0.1\n"))
    assert "hyg-timeout-zero" in rules(audit("timeout 0\nport 6379\nbind 127.0.0.1\n"))
    assert "hyg-tcp-keepalive-zero" in rules(audit("tcp-keepalive 0\nport 6379\nbind 127.0.0.1\n"))
    assert "hyg-maxclients-high" in rules(audit("maxclients 20000\nport 6379\nbind 127.0.0.2\n"))


def test_file_structural_families():
    assert "file-duplicate-directive" in rules(audit("port 6379\nport 6380\nbind 127.0.0.1\n"))
    assert "file-include-unresolved" in rules(audit("include missing.conf\nport 6379\nbind 127.0.0.1\n"))
    assert "file-include-unresolved" not in rules(audit("include extra.conf\nport 6379\nbind 127.0.0.1\n",
                                                         include_files={"extra.conf": "maxmemory 64mb\n"}))
    assert "file-aclfile-and-user" in rules(audit("aclfile u.acl\nuser app on nopass\nport 6379\nbind 127.0.0.1\n", acl_text=ACL_OFF))
    dup = audit("user app on " + H + " ~app:* -@all +get\nuser app on " + H + " ~app:* -@all +set\nport 6379\nbind 127.0.0.1\n")
    assert "file-user-duplicate" in rules(dup)
    unres = audit_paths(["/nonexistent/nope.conf"])
    assert "file-unreadable" in rules(unres) and unres.verdict == "hold"
    unres_acl = audit("aclfile nope.acl\nport 6379\nbind 127.0.0.1\n")
    assert "file-aclfile-unresolved" in rules(unres_acl) and unres_acl.verdict == "hold"


def test_aclfile_issue_families():
    base = "aclfile u.acl\nport 6379\nbind 127.0.0.1\n"
    r = audit(base, acl_text="# comment\nuser default off\n")
    assert "acl-file-comment-line" in rules(r)
    r = audit(base, acl_text="user default off\nadmin on nopass\n")
    assert "acl-file-not-user-line" in rules(r)
    r = audit(base, acl_text=f"user default off\nuser app on {H} ~a:* +get\nuser app on {H} ~b:* +set\n")
    assert "acl-file-duplicate-user" in rules(r)
    r = audit(base, acl_text='user default off\nuser app on >"abc\n')
    assert "acl-file-syntax" in rules(r)
    r = audit(base, acl_text=f"user default off\nuser broken on #abcd ~a:* +get\n")
    assert "acl-hash-invalid" in rules(r) and r.verdict == "hold"


def test_acl_user_rule_families():
    base = "aclfile u.acl\nport 6379\nbind 127.0.0.1\n"

    def acl(users):
        return audit(base, acl_text="user default off\n" + users)

    assert "acl-user-nopass" in rules(acl("user u on nopass ~app:* -@all +get\n"))
    assert "acl-user-on-no-password" in rules(acl("user u on ~app:* -@all +get\n"))
    assert "acl-user-off" in rules(acl(f"user u off {H} ~app:* -@all +get\n"))
    assert "acl-user-no-commands" in rules(acl(f"user u on {H} resetchannels\n"))
    assert "acl-plaintext-password" in rules(acl("user u on >shortpw ~app:* -@all +get\n"))
    assert "acl-password-short" in rules(acl("user u on >shortpw ~app:* -@all +get\n"))
    assert "acl-password-common" in rules(acl("user u on >password ~app:* -@all +get\n"))
    assert "acl-hash-weak" in rules(acl(f"user u on {REDIS_HASH} ~app:* -@all +get\n"))
    assert "acl-hash-invalid" in rules(acl("user u on #xyz ~app:* -@all +get\n"))
    assert "acl-allkeys" in rules(acl(f"user u on {H} ~* &app:* -@all +get\n"))
    assert "acl-allkeys-readonly" in rules(acl(f"user u on {H} %R~* resetchannels -@all +get\n"))
    assert "acl-allchannels" in rules(acl(f"user u on {H} ~app:* &* -@all +publish\n"))
    assert "acl-allcommands" in rules(acl(f"user u on {H} ~app:* resetchannels +@all\n"))
    assert "acl-admin-equivalent" in rules(acl(f"user u on {H} ~* resetchannels +@all\n"))
    assert "acl-dangerous-allowed" in rules(acl(f"user u on {H} ~app:* resetchannels -@all +@dangerous\n"))
    assert "acl-admin-allowed" in rules(acl(f"user u on {H} ~app:* resetchannels -@all +@admin\n"))
    assert "acl-command-unknown" in rules(acl(f"user u on {H} ~app:* resetchannels -@all +gett\n"))
    assert "acl-category-unknown" in rules(acl(f"user u on {H} ~app:* resetchannels -@all +@nosuch\n"))
    assert "acl-user-token-unknown" in rules(acl(f"user u on {H} ~app:* resetchannels -@all +get bogus\n"))
    assert "acl-selector-unbalanced" in rules(acl(f"user u on {H} ~app:* resetchannels -@all (+get ~a:*\n"))
    assert "acl-pattern-after-allkeys" in rules(acl(f"user u on {H} ~* ~app:* resetchannels -@all +get\n"))
    assert "acl-channel-after-allchannels" in rules(acl(f"user u on {H} ~app:* &* &x -@all +subscribe\n"))
    assert "acl-key-pattern-broad" in rules(acl(f"user u on {H} ~a* resetchannels -@all +get\n"))
    assert "acl-channel-pattern-broad" in rules(acl(f"user u on {H} ~app:* &a* -@all +subscribe\n"))
    assert "acl-commands-without-keys" in rules(acl(f"user u on {H} resetchannels -@all +get\n"))
    assert "acl-pubsub-without-channels" in rules(acl(f"user u on {H} ~events:* resetchannels -@all +publish\n"))
    assert "acl-keyflags-block-commands" in rules(acl(f"user u on {H} %R~r:* resetchannels -@all +@read +@write\n"))
    assert "acl-selector-broad" in rules(acl(f"user u on {H} resetchannels -@all (+@all ~*)\n"))
    assert "acl-selector-no-commands" in rules(acl(f"user u on {H} resetchannels -@all (~x:*)\n"))
    assert "acl-user-empty-name" in rules(acl(f'user "" on {H} ~x:* -@all +get\n'))
    # 깨끗한 사용자는 아무 규칙도 걸리지 않는다
    clean_user = acl(f"user u on {H} resetchannels -@all +@read +@write -@dangerous -@admin ~app:* &app:events:*\n")
    assert [f for f in clean_user.findings if f.area == "acluser"] == []


def test_acl_pubsub_default_allchannels_warn():
    r = audit("acl-pubsub-default allchannels\nport 6379\nbind 127.0.0.1\n")
    assert "acl-pubsub-default-allchannels" in rules(r)


def test_file_dataset_missing_hold():
    db = CommandDB({}, {})
    res = audit_text("port 6379\nbind 127.0.0.1\n", db=db)
    assert "file-dataset-missing" in rules(res) and res.verdict == "hold"


def test_quiet_when_clean_across_all_scenarios():
    res = clean(acl=f"user default off\nuser app on {H} resetchannels -@all +@read +@write -@dangerous -@admin ~app:* &app:events:*\n")
    assert res.findings == [] and res.verdict == "pass"


def test_before_and_after_examples():
    before = audit_paths([BEFORE_CONF], acl_path=BEFORE_ACL)
    after = audit_paths([AFTER_CONF], acl_path=AFTER_ACL)
    assert before.score == 0 and before.verdict == "hold"
    assert before.counts["block"] == 17
    assert len(before.findings) == 112
    assert after.score == 100 and after.verdict == "pass" and after.findings == []
    assert before.stats["directives"] == 48 and before.stats["users"] == 24
    assert after.stats["directives"] == 43 and after.stats["users"] == 4


def test_compare_audits_examples():
    before = audit_paths([BEFORE_DIR])
    after = audit_paths([AFTER_DIR])
    cmp = compare_audits(before, after)
    assert cmp["before"]["score"] == 0 and cmp["after"]["score"] == 100
    assert "acl-file-comment-line" in cmp["resolved_rules"]
    assert "net-bind-wildcard" in cmp["resolved_rules"]
    assert len(cmp["new_rules"]) == 0
    assert cmp["resolved_findings"] > 80
    assert cmp["counts_delta"]["block"] == -17


def test_stats_and_dict_shape():
    res = audit_paths([BEFORE_DIR])
    payload = res.to_dict()
    assert payload["score"] == 0 and payload["rule_count"] == RULE_COUNT
    assert payload["counts"]["block"] == 17
    assert all({"rule", "area", "severity", "title", "message"} <= set(f) for f in payload["findings"])
    assert res.stats["aclfile"] is True and res.stats["users_enabled"] == 23
    assert res.stats["commands_known"] == 394 and res.stats["params_known"] == 203
    assert res.stats["has_selectors"] is True
