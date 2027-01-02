#!/usr/bin/env python3
"""독립 대조 — 실제 Redis 8.0.2 서버와 우리 계산을 맞대 본다.

    REDIS_GUARD_REDIS_SERVER=/path/to/redis-server \
    REDIS_GUARD_REDIS_LIBDIR=/path/to/libdir \
    python3 tools/crosscheck.py --out work/crosscheck.json [--corpus /path/to/corpus] [--fast]

하는 일:
  1. ACL 평가 — 합성 사용자 14명 × 명령 40여 가지를 `ACL DRYRUN` 결과와 비교 (허용/거부)
     · 같은 사용자들의 `ACL GETUSER`(켬/끔 · nopass · 해시 · 키 · 채널 · 선택자)와 비교
  2. redis.conf 유효 설정 — 실제 서버의 `CONFIG GET` 과 우리 effective_config 비교
  3. 공개 코퍼스 — redis.conf 130개를 실제 Redis 8.0.2 로 띄워 보고, 시작 가능/불가 예측과 대조
     · *.acl 83개도 같은 방식으로 시작 가능/불가를 대조
Redis 바이너리는 저장소에 넣지 않는다 (Debian redis-server 8.0.2-3+deb13u3 사용).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from redis_guard.acl import sha256_hex, check_permission, render_acl_line, user_fingerprint  # noqa: E402
from redis_guard.audit import audit_paths, audit_text  # noqa: E402
from redis_guard.bundle import parse_acl_text  # noqa: E402
from redis_guard.commands import load_db  # noqa: E402
from redis_guard.conf import SPECS, effective_config, parse_config_text  # noqa: E402

KST = timezone(timedelta(hours=9))


# --------------------------------------------------------------------------- RESP


class Resp:
    def __init__(self, sock_path: str):
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.s.settimeout(5)
        self.s.connect(sock_path)
        self.f = self.s.makefile("rb")

    def cmd(self, *args):
        buf = b"*%d\r\n" % len(args)
        for a in args:
            if isinstance(a, str):
                a = a.encode()
            buf += b"$%d\r\n%s\r\n" % (len(a), a)
        self.s.sendall(buf)
        return self._read()

    def _read(self):
        line = self.f.readline()
        if not line:
            return None
        t, body = line[:1], line[1:-2]
        if t == b"+":
            return body.decode()
        if t == b"-":
            return "ERR:" + body.decode()
        if t == b":":
            return int(body)
        if t == b"$":
            n = int(body)
            if n == -1:
                return None
            data = self.f.read(n)
            self.f.read(2)
            return data.decode(errors="replace")
        if t == b"*":
            n = int(body)
            if n == -1:
                return None
            return [self._read() for _ in range(n)]
        return line

    def close(self):
        try:
            self.f.close()
            self.s.close()
        except OSError:
            pass


class RedisHarness:
    def __init__(self, exe: str, libdir: str | None = None):
        self.exe = exe
        self.libdir = libdir

    def env(self) -> dict:
        env = dict(os.environ)
        if self.libdir:
            prev = env.get("LD_LIBRARY_PATH", "")
            env["LD_LIBRARY_PATH"] = self.libdir + (":" + prev if prev else "")
        return env

    def start(self, conf_text: str, extra_dir: dict[str, str] | None = None, timeout: float = 3.0):
        d = tempfile.mkdtemp(prefix="rgx_")
        if extra_dir:
            for name, content in extra_dir.items():
                p = Path(d) / name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding="utf-8")
        sock = os.path.join(d, "r.sock")
        log = os.path.join(d, "log.txt")
        conf = os.path.join(d, "redis.conf")
        text = conf_text.rstrip("\n") + "\n"
        text += f"port 0\nunixsocket {sock}\ndir {d}\nlogfile {log}\ndaemonize no\n"
        Path(conf).write_text(text, encoding="utf-8")
        proc = subprocess.Popen([self.exe, conf], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                env=self.env(), cwd=d)
        deadline = time.time() + timeout
        up = False
        while time.time() < deadline:
            if os.path.exists(sock):
                up = True
                break
            if proc.poll() is not None:
                break
            time.sleep(0.02)
        out = ""
        if not up and proc.poll() is not None:
            try:
                out = proc.stdout.read().decode(errors="replace")
            except Exception:
                out = ""
            if os.path.exists(log):
                out += "\n" + Path(log).read_text(errors="replace")
        return {"dir": d, "sock": sock, "proc": proc, "up": up, "out": out}

    def stop(self, srv: dict, keep: bool = False):
        try:
            if srv["up"]:
                r = Resp(srv["sock"])
                try:
                    r.cmd("SHUTDOWN", "NOSAVE")
                except OSError:
                    pass
                r.close()
        except Exception:
            pass
        try:
            srv["proc"].wait(timeout=2)
        except Exception:
            srv["proc"].kill()
        if not keep:
            shutil.rmtree(srv["dir"], ignore_errors=True)

    def start_conf(self, conf_text: str):
        return self.start(conf_text)

    def start_aclfile(self, acl_path: str):
        return self.start(f"aclfile {acl_path}\n")


# --------------------------------------------------------------------------- 1. ACL


ACL_HASH = "#" + sha256_hex("Crosscheck-Strong-2027!pw")
ACL_TEXT = f"""user default off
user app on {ACL_HASH} resetchannels -@all +@read +@write ~app:* &app:events:*
user reader on {ACL_HASH} resetchannels -@all +@read -@dangerous -@admin ~read:*
user cfg on {ACL_HASH} resetchannels -@all +config|get ~*
user sel on {ACL_HASH} resetchannels -@all +get ~a:* (+set ~b:*)
user rw on {ACL_HASH} resetchannels -@all +@read +@write %R~r:* %W~w:*
user multi on {ACL_HASH} resetchannels -@all +select|0 +select|1 ~*
user star on {ACL_HASH} ~* &* +@all
user glob on {ACL_HASH} resetchannels -@all +get ~svc:[0-9]?* ~cache:*
user chan on {ACL_HASH} resetchannels -@all +@pubsub &news:* &alerts:[0-9]*
user nopw on nopass ~x:* -@all +get
user offuser off {ACL_HASH} ~x:* -@all +get
user firstarg on {ACL_HASH} resetchannels -@all +get|foo ~*
user denied on {ACL_HASH} resetchannels -@all +@all -config|set ~*
user odd on {ACL_HASH} resetchannels -@all +@read +@write ~k:*
"""

ACL_CASES = [
    # (label, redis args, our command, our args list, keys, channel)
    ("GET app:1", ["GET", "app:1"], "GET", ["GET", "app:1"], ["app:1"], None),
    ("SET app:1 v", ["SET", "app:1", "v"], "SET", ["SET", "app:1", "v"], ["app:1"], None),
    ("DEL app:1", ["DEL", "app:1"], "DEL", ["DEL", "app:1"], ["app:1"], None),
    ("GET other:1", ["GET", "other:1"], "GET", ["GET", "other:1"], ["other:1"], None),
    ("MGET app:1 app:2", ["MGET", "app:1", "app:2"], "MGET", ["MGET", "app:1", "app:2"], ["app:1", "app:2"], None),
    ("EXISTS read:1", ["EXISTS", "read:1"], "EXISTS", ["EXISTS", "read:1"], ["read:1"], None),
    ("DEL read:1", ["DEL", "read:1"], "DEL", ["DEL", "read:1"], ["read:1"], None),
    ("KEYS *", ["KEYS", "*"], "KEYS", ["KEYS", "*"], [], None),
    ("CONFIG GET maxmemory", ["CONFIG", "GET", "maxmemory"], "CONFIG", ["CONFIG", "GET", "maxmemory"], [], None),
    ("CONFIG SET maxmemory 1", ["CONFIG", "SET", "maxmemory", "1"], "CONFIG", ["CONFIG", "SET", "maxmemory", "1"], [], None),
    ("ACL LIST", ["ACL", "LIST"], "ACL", ["ACL", "LIST"], [], None),
    ("SELECT 0", ["SELECT", "0"], "SELECT", ["SELECT", "0"], [], None),
    ("SELECT 1", ["SELECT", "1"], "SELECT", ["SELECT", "1"], [], None),
    ("SELECT 2", ["SELECT", "2"], "SELECT", ["SELECT", "2"], [], None),
    ("GET foo", ["GET", "foo"], "GET", ["GET", "foo"], ["foo"], None),
    ("GET a:1", ["GET", "a:1"], "GET", ["GET", "a:1"], ["a:1"], None),
    ("SET b:1 x", ["SET", "b:1", "x"], "SET", ["SET", "b:1", "x"], ["b:1"], None),
    ("GET b:1", ["GET", "b:1"], "GET", ["GET", "b:1"], ["b:1"], None),
    ("SET a:1 x", ["SET", "a:1", "x"], "SET", ["SET", "a:1", "x"], ["a:1"], None),
    ("EXISTS r:1", ["EXISTS", "r:1"], "EXISTS", ["EXISTS", "r:1"], ["r:1"], None),
    ("DEL r:1", ["DEL", "r:1"], "DEL", ["DEL", "r:1"], ["r:1"], None),
    ("SET w:1 v", ["SET", "w:1", "v"], "SET", ["SET", "w:1", "v"], ["w:1"], None),
    ("GET w:1", ["GET", "w:1"], "GET", ["GET", "w:1"], ["w:1"], None),
    ("PUBLISH news:1 m", ["PUBLISH", "news:1", "m"], "PUBLISH", ["PUBLISH", "news:1", "m"], [], "news:1"),
    ("PUBLISH other m", ["PUBLISH", "other", "m"], "PUBLISH", ["PUBLISH", "other", "m"], [], "other"),
    ("PUBLISH alerts:7 m", ["PUBLISH", "alerts:7", "m"], "PUBLISH", ["PUBLISH", "alerts:7", "m"], [], "alerts:7"),
    ("PUBLISH alerts:x m", ["PUBLISH", "alerts:x", "m"], "PUBLISH", ["PUBLISH", "alerts:x", "m"], [], "alerts:x"),
    ("SUBSCRIBE news:1", ["SUBSCRIBE", "news:1"], "SUBSCRIBE", ["SUBSCRIBE", "news:1"], [], "news:1"),
    ("SUBSCRIBE other", ["SUBSCRIBE", "other"], "SUBSCRIBE", ["SUBSCRIBE", "other"], [], "other"),
    ("PSUBSCRIBE news:*", ["PSUBSCRIBE", "news:*"], "PSUBSCRIBE", ["PSUBSCRIBE", "news:*"], [], "news:*"),
    ("PSUBSCRIBE other*", ["PSUBSCRIBE", "other*"], "PSUBSCRIBE", ["PSUBSCRIBE", "other*"], [], "other*"),
    ("GET svc:12", ["GET", "svc:12"], "GET", ["GET", "svc:12"], ["svc:12"], None),
    ("GET svc:123", ["GET", "svc:123"], "GET", ["GET", "svc:123"], ["svc:123"], None),
    ("GET svc:1a", ["GET", "svc:1a"], "GET", ["GET", "svc:1a"], ["svc:1a"], None),
    ("GET cache:9", ["GET", "cache:9"], "GET", ["GET", "cache:9"], ["cache:9"], None),
    ("PING", ["PING"], "PING", ["PING"], [], None),
    ("FLUSHALL", ["FLUSHALL"], "FLUSHALL", ["FLUSHALL"], [], None),
    ("GET x:1 (nopw)", ["GET", "x:1"], "GET", ["GET", "x:1"], ["x:1"], None),
    ("GET k:1 (odd)", ["GET", "k:1"], "GET", ["GET", "k:1"], ["k:1"], None),
    ("SET k:1 v (odd)", ["SET", "k:1", "v"], "SET", ["SET", "k:1", "v"], ["k:1"], None),
]


def _live_tokens(text) -> list[str]:
    if not text:
        return []
    if isinstance(text, list):
        return [str(x) for x in text]
    return str(text).split()


def crosscheck_acl(h: RedisHarness) -> dict:
    db = load_db()
    d = tempfile.mkdtemp(prefix="rgx_acl_")
    acl_path = os.path.join(d, "users.acl")
    Path(acl_path).write_text(ACL_TEXT, encoding="utf-8")
    srv = h.start_aclfile(acl_path)
    result = {"started": srv["up"], "users": 0, "getuser_checked": 0, "getuser_mismatch": 0,
              "dryrun_cases": 0, "dryrun_match": 0, "dryrun_mismatch": 0, "mismatches": [],
              "getuser_mismatches": [], "disabled_users_skipped": 0,
              "disabled_note": "Redis ACL DRYRUN 은 off 사용자도 권한 비트만 계산해 OK 를 돌려준다 — 로그인이 안 되는 사용자라 DRYRUN 비교에서 뺐다"}
    if not srv["up"]:
        result["error"] = srv["out"][-500:]
        h.stop(srv)
        return result
    try:
        r = Resp(srv["sock"])
        auth = r.cmd("AUTH", "default", "")  # default off → not used; just check server alive
        # users from our parser
        our = parse_acl_text(ACL_TEXT, "users.acl", db=db)
        # ACL GETUSER requires admin: use direct socket authenticated? default is off and no admin known.
        # Authenticate as 'star' (+@all) with the hashed password? We only know sha256, not plaintext.
        # We know the plaintext used to make the hash.
        r.close()
        r = Resp(srv["sock"])
        resp = r.cmd("AUTH", "star", "Crosscheck-Strong-2027!pw")
        # live users
        for u in our.entries:
            result["users"] += 1
            live = r.cmd("ACL", "GETUSER", u.name)
            if not isinstance(live, list):
                result["getuser_mismatches"].append({"user": u.name, "live": str(live)})
                result["getuser_mismatch"] += 1
                continue
            kv = {}
            for i in range(0, len(live), 2):
                kv[live[i]] = live[i + 1]
            flags = kv.get("flags", [])
            live_state = {
                "enabled": "on" in flags,
                "nopass": "nopass" in flags,
                "passwords": sorted(kv.get("passwords", [])),
                "keys": sorted(_live_tokens(kv.get("keys", ""))),
                "channels": sorted(_live_tokens(kv.get("channels", ""))),
                "selectors": len(kv.get("selectors", [])),
            }
            ours = {
                "enabled": u.enabled,
                "nopass": u.nopass,
                "passwords": sorted(u.passwords),
                "keys": sorted(u.key_pattern_tokens()),
                "channels": sorted(u.channel_tokens()),
                "selectors": len(u.selectors),
            }
            result["getuser_checked"] += 1
            if live_state != ours:
                result["getuser_mismatch"] += 1
                result["getuser_mismatches"].append({"user": u.name, "live": live_state, "ours": ours})
            # per-selector keys/channels
            for idx, sel in enumerate(u.selectors):
                live_sel = kv.get("selectors", [])[idx]
                skv = {}
                for i in range(0, len(live_sel), 2):
                    skv[live_sel[i]] = live_sel[i + 1]
                lk = sorted(_live_tokens(skv.get("keys", "")))
                ok = sorted(["~*"] if sel.allkeys else [k.token() for k in sel.keys])
                lc = sorted(_live_tokens(skv.get("channels", "")))
                oc = sorted(["&*"] if sel.allchannels else ["&" + c for c in sel.channels])
                result["getuser_checked"] += 1
                if lk != ok or lc != oc:
                    result["getuser_mismatch"] += 1
                    result["getuser_mismatches"].append({"user": u.name, "selector": idx, "live": [lk, lc], "ours": [ok, oc]})
        # DRYRUN matrix — off 사용자는 뺀다 (DRYRUN 이 enabled 를 보지 않는다)
        for u in our.entries:
            if not u.enabled:
                result["disabled_users_skipped"] += len(ACL_CASES)
                continue
            for label, redis_args, command, our_args, keys, channel in ACL_CASES:
                result["dryrun_cases"] += 1
                live = r.cmd("ACL", "DRYRUN", u.name, *redis_args)
                live_ok = live == "OK"
                ours_res = check_permission(u, db, command, keys=keys, channel=channel,
                                            args=[a for a in our_args[1:]])
                ours_ok = ours_res.allowed
                if live_ok == ours_ok:
                    result["dryrun_match"] += 1
                else:
                    result["dryrun_mismatch"] += 1
                    if len(result["mismatches"]) < 40:
                        result["mismatches"].append({"user": u.name, "case": label, "live": str(live),
                                                     "ours": ours_res.allowed, "reason": ours_res.detail})
        r.close()
    finally:
        h.stop(srv)
        shutil.rmtree(d, ignore_errors=True)
    return result


# --------------------------------------------------------------------------- 2. CONFIG


SYNTH_CONFIGS = {
    "basic": "port 6379\nbind 127.0.0.1\nprotected-mode yes\nmaxmemory 512mb\nmaxmemory-policy allkeys-lru\nappendonly yes\nappendfsync everysec\ntimeout 300\ntcp-keepalive 300\nloglevel notice\nsave 900 1\nsave 300 10\n",
    "quotes": "requirepass \"a b c\"\nport 6379\nbind 127.0.0.1\n",
    "escapes": "requirepass \"\\x41BC\"\nport 6379\nbind 127.0.0.1\n",
    "single": "requirepass 'a b'\nport 6379\nbind 127.0.0.1\n",
    "dup": "port 6379\nport 6380\nmaxmemory 100mb\nmaxmemory 2gb\nbind 127.0.0.1\n",
    "save_clear": "save \"\"\nport 6379\nbind 127.0.0.1\n",
    "save_add": "save 100 5\nsave 200 10\nport 6379\nbind 127.0.0.1\n",
    "acl_pubsub": "acl-pubsub-default resetchannels\nuser app on nopass ~app:* +get\nport 6379\nbind 127.0.0.1\n",
    "limits": "port 6379\nbind 127.0.0.1 -::1\nmaxclients 1500\ndatabases 8\nlua-time-limit 7000\nproto-max-bulk-len 100mb\nslowlog-log-slower-than -1\nslowlog-max-len 64\nlatency-monitor-threshold 50\n",
    "tls": "port 0\ntls-port 0\nbind 127.0.0.1\ntls-protocols \"TLSv1.2 TLSv1.3\"\n",
    "repl": "port 6379\nbind 127.0.0.1\nreplicaof 10.0.0.2 6379\nmasterauth \"replica secret 123\"\nmasteruser repl\nreplica-read-only no\nreplica-priority 50\n",
    "cluster": "port 6379\nbind 127.0.0.1\ncluster-enabled yes\ncluster-node-timeout 9000\ncluster-require-full-coverage no\ncluster-allow-reads-when-down yes\n",
    "persist": "port 6379\nbind 127.0.0.1\nappendonly yes\nappendfsync always\nauto-aof-rewrite-percentage 150\nauto-aof-rewrite-min-size 32mb\nrdbchecksum no\nrdbcompression no\nstop-writes-on-bgsave-error no\nsanitize-dump-payload yes\naof-load-truncated no\naof-use-rdb-preamble no\ndbfilename dump.rdb\nappendfilename \"custom.aof\"\n",
    "bool_false": "port 6379\nbind 127.0.0.1\nprotected-mode no\ndaemonize no\ncluster-enabled no\nreplica-serve-stale-data yes\n",
}

# 비교에서 빼는 키 — 하네스가 덮어쓰거나(port·unixsocket·dir·logfile·daemonize) 파일 경로가 환경마다 다르다
CONFIG_SKIP = {"port", "unixsocket", "dir", "logfile", "daemonize", "tls-cert-file", "tls-key-file",
               "tls-ca-cert-file", "tls-ca-cert-dir", "unixsocketperm", "pidfile", "bind"}
MODEL_KEYS = [k for k in SPECS if k not in ("save", "loadmodule", "rename-command", "user", "bind")
              and k not in CONFIG_SKIP]


def crosscheck_config(h: RedisHarness) -> dict:
    db = load_db()
    result = {"configs": 0, "compared_values": 0, "match": 0, "mismatch": 0, "mismatches": [],
              "start_failures": []}
    for name, text in SYNTH_CONFIGS.items():
        result["configs"] += 1
        eff = effective_config(parse_config_text(text, f"{name}.conf", db=db), db)
        srv = h.start_conf(text)
        if not srv["up"]:
            result["start_failures"].append({"config": name, "out": srv["out"][-300:]})
            h.stop(srv)
            continue
        try:
            r = Resp(srv["sock"])
            pw = eff.get("requirepass", "")
            if pw:
                auth = r.cmd("AUTH", pw)
            for key in MODEL_KEYS:
                live = r.cmd("CONFIG", "GET", key)
                if not isinstance(live, list) or len(live) < 2:
                    continue
                live_val = str(live[1])
                ours = eff.get(key, "")
                # Redis 는 requirepass/masterauth 를 그대로, 메모리는 바이트, bool 은 yes/no 로 돌려준다
                result["compared_values"] += 1
                if live_val == ours or (ours == "" and live_val == ""):
                    result["match"] += 1
                else:
                    result["mismatch"] += 1
                    if len(result["mismatches"]) < 40:
                        result["mismatches"].append({"config": name, "key": key, "live": live_val, "ours": ours})
            r.close()
        finally:
            h.stop(srv)
    return result


# --------------------------------------------------------------------------- 3. CORPUS


STARTUP_RULES = {
    "file-unbalanced-quote", "file-unknown-directive", "file-wrong-arity", "file-bad-bool",
    "file-bad-number", "file-bad-memory", "file-bad-enum", "file-save-invalid", "file-bad-filename",
    "file-aclfile-and-user", "file-user-duplicate", "file-rename-unknown", "file-rename-collision",
    "repl-replicaof-bad-port", "tls-port-without-cert", "tls-ca-missing",
    "acl-file-comment-line", "acl-file-not-user-line", "acl-file-duplicate-user", "acl-file-syntax",
    "acl-command-unknown", "acl-category-unknown", "acl-user-token-unknown", "acl-selector-unbalanced",
    "acl-pattern-after-allkeys", "acl-channel-after-allchannels", "acl-hash-invalid",
    "acl-user-empty-name",
}


def predicted_start_failure(findings) -> list[str]:
    return sorted({f.rule for f in findings if f.rule in STARTUP_RULES})


def crosscheck_corpus_conf(h: RedisHarness, corpus: Path, limit: int = 0) -> dict:
    manifest = json.loads((corpus / "manifest.json").read_text(encoding="utf-8"))
    entries = [m for m in manifest if m["kind"] == "conf"]
    if limit:
        entries = entries[:limit]
    res = {"files": 0, "started": 0, "failed": 0, "agree": 0, "disagree": 0, "mismatches": [],
           "fail_reasons": {}, "parsed_ok": 0, "env_dir_missing": 0, "compared": 0}
    for m in entries:
        fp = corpus / "conf" / m["file"]
        if not fp.exists():
            continue
        text = fp.read_text(encoding="utf-8", errors="replace")
        a = audit_text(text, conf_name=fp.name)
        pred = predicted_start_failure(a.findings)
        res["files"] += 1
        srv = h.start_conf(text)
        up = srv["up"]
        reason = ""
        if not up:
            tail = srv["out"][-600:]
            if "No such file or directory" in tail or "can't open config file" in tail:
                reason = "env-missing-file"   # 그 환경에 없는 dir·include·모듈 경로 — 모델이 알 수 없다
                res["env_dir_missing"] += 1
            elif "FATAL CONFIG FILE ERROR" in tail:
                reason = "fatal-config"
            elif "Aborting Redis startup because of ACL errors" in tail:
                reason = "acl-file"
            elif "Unresolved Configuration" in tail or "Module Configuration detected" in tail:
                reason = "unresolved"
            elif "Failed to configure TLS" in tail or "No tls-cert-file" in tail:
                reason = "tls"
            elif "Fatal error, can't open config file" in tail:
                reason = "include-missing"
            elif "Duplicate user" in tail:
                reason = "duplicate-user"
            elif "Configuring Redis with users defined" in tail:
                reason = "acl-conflict"
            elif "error loading the config file" in tail or "Bad directive" in tail:
                reason = "config-parse"
            else:
                reason = "other"
            res["fail_reasons"][reason] = res["fail_reasons"].get(reason, 0) + 1
        res["started" if up else "failed"] += 1
        h.stop(srv)
        predicted_fail = bool(pred)
        env_skip = (not up) and reason in ("env-missing-file",)
        if env_skip:
            # 그 환경에 없는 dir·include·모듈 경로 — 모델이 알 수 없는 것이라 대조에서 뺀다
            continue
        res["compared"] = res.get("compared", 0) + 1
        if predicted_fail == (not up):
            res["agree"] += 1
        else:
            res["disagree"] += 1
            if len(res["mismatches"]) < 40:
                res["mismatches"].append({"repo": m["repo"], "path": m["path"], "started": up,
                                          "predicted_fail": predicted_fail, "predicted_rules": pred,
                                          "reason": reason, "tail": srv["out"][-250:]})
    return res


def crosscheck_corpus_acl(h: RedisHarness, corpus: Path, limit: int = 0) -> dict:
    manifest = json.loads((corpus / "manifest.json").read_text(encoding="utf-8"))
    entries = [m for m in manifest if m["kind"] == "acl"]
    if limit:
        entries = entries[:limit]
    db = load_db()
    res = {"files": 0, "accepted": 0, "rejected": 0, "agree": 0, "disagree": 0, "mismatches": []}
    for m in entries:
        fp = corpus / "acl" / m["file"]
        if not fp.exists():
            continue
        text = fp.read_text(encoding="utf-8", errors="replace")
        doc = parse_acl_text(text, fp.name, db=db)
        problems = [i.rule for i in doc.issues]
        for u in doc.entries:
            problems.extend(e.rule for e in u.errors)
        predicted_reject = bool(problems)
        res["files"] += 1
        # Redis 는 aclfile 에 절대 경로를 쓴다 — 파일은 그대로, 이름만 users.acl 로 복사
        d = tempfile.mkdtemp(prefix="rgx_aclcorp_")
        acl_copy = os.path.join(d, "users.acl")
        Path(acl_copy).write_text(text, encoding="utf-8")
        srv = h.start_aclfile(acl_copy)
        up = srv["up"]
        res["accepted" if up else "rejected"] += 1
        h.stop(srv)
        shutil.rmtree(d, ignore_errors=True)
        if predicted_reject == (not up):
            res["agree"] += 1
        else:
            res["disagree"] += 1
            if len(res["mismatches"]) < 40:
                res["mismatches"].append({"repo": m["repo"], "path": m["path"], "accepted": up,
                                          "predicted_reject": predicted_reject, "problems": sorted(set(problems)),
                                          "tail": srv["out"][-250:]})
    return res


# --------------------------------------------------------------------------- main


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--redis-server", default=os.environ.get("REDIS_GUARD_REDIS_SERVER", ""))
    ap.add_argument("--redis-libdir", default=os.environ.get("REDIS_GUARD_REDIS_LIBDIR", ""))
    ap.add_argument("--corpus", default="/workspace/.tmp-day47/corpus")
    ap.add_argument("--out", default=str(ROOT / "work" / "crosscheck.json"))
    ap.add_argument("--fast", action="store_true", help="코퍼스는 앞 30개만")
    args = ap.parse_args(argv)
    exe = args.redis_server or shutil.which("redis-server")
    if not exe or not Path(exe).exists():
        raise SystemExit("redis-server 바이너리가 필요합니다 — REDIS_GUARD_REDIS_SERVER 로 경로를 주세요")
    h = RedisHarness(exe, args.redis_libdir or None)
    ver = subprocess.run([exe, "--version"], capture_output=True, text=True, env=h.env()).stdout.strip()
    out = {"generated_by": "tools/crosscheck.py",
           "generated_at": datetime.now(KST).isoformat(timespec="seconds"),
           "redis": ver}
    print("ACL 대조…", flush=True)
    out["acl"] = crosscheck_acl(h)
    print("  ", {k: out["acl"][k] for k in ("started", "users", "getuser_checked", "getuser_mismatch",
                                             "dryrun_cases", "dryrun_match", "dryrun_mismatch")}, flush=True)
    print("CONFIG 대조…", flush=True)
    out["config"] = crosscheck_config(h)
    print("  ", {k: out["config"][k] for k in ("configs", "compared_values", "match", "mismatch")}, flush=True)
    corpus = Path(args.corpus)
    if (corpus / "manifest.json").exists():
        print("코퍼스 redis.conf 대조…", flush=True)
        out["corpus_conf"] = crosscheck_corpus_conf(h, corpus, limit=30 if args.fast else 0)
        print("  ", {k: out["corpus_conf"][k] for k in ("files", "started", "failed", "agree", "disagree")}, flush=True)
        print("코퍼스 .acl 대조…", flush=True)
        out["corpus_acl"] = crosscheck_corpus_acl(h, corpus, limit=30 if args.fast else 0)
        print("  ", {k: out["corpus_acl"][k] for k in ("files", "accepted", "rejected", "agree", "disagree")}, flush=True)
    p = Path(args.out)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("written", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
