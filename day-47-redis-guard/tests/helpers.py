from __future__ import annotations

from pathlib import Path

from redis_guard.acl import sha256_hex
from redis_guard.audit import audit_paths, audit_text

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
BEFORE_DIR = EXAMPLES / "before"
AFTER_DIR = EXAMPLES / "after"
BEFORE_CONF = BEFORE_DIR / "redis.conf"
BEFORE_ACL = BEFORE_DIR / "users.acl"
AFTER_CONF = AFTER_DIR / "redis.conf"
AFTER_ACL = AFTER_DIR / "users.acl"

STRONG = "Strong-Password-2027!x"
STRONG_HASH = sha256_hex(STRONG)
GOOD_HASH = "#" + sha256_hex("Good-Strong-2027!xyz")
REDIS_HASH = "#" + sha256_hex("redis")


def audit(conf_text: str = "port 6379\nbind 127.0.0.1\n", acl_text: str | None = None,
          include_files: dict[str, str] | None = None, name: str = "redis.conf", acl_name: str = "users.acl"):
    return audit_text(conf_text, conf_name=name, acl_text=acl_text, acl_name=acl_name,
                      include_files=include_files)


def rules(result) -> set[str]:
    return {f.rule for f in result.findings}


def clean_conf(**overrides) -> str:
    """after 예제와 같은 깨끗한 설정 본문 (테스트용 최소)."""
    base = {
        "bind": "127.0.0.1", "port": "6379", "protected-mode": "yes", "timeout": "300",
        "tcp-keepalive": "300", "maxclients": "1000", "daemonize": "yes",
        "pidfile": "/run/redis/redis.pid", "logfile": "/var/log/redis/redis.log",
        "loglevel": "notice", "dir": "/var/lib/redis", "maxmemory": "512mb",
        "save": "900 1", "appendonly": "yes", "appendfsync": "everysec",
        "aof-load-truncated": "no", "sanitize-dump-payload": "yes",
        "latency-monitor-threshold": "100", "enable-debug-command": "no",
        "enable-module-command": "no", "enable-protected-configs": "no",
        "lua-time-limit": "5000", "proto-max-bulk-len": "512mb",
        "acl-pubsub-default": "resetchannels",
    }
    base.update({k.replace("_", "-"): v for k, v in overrides.items()})
    return "\n".join(f"{k} {v}" for k, v in base.items()) + "\n"
