"""테스트 도우미 — 설정 문자열을 모델로, 폴더를 프로젝트로."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from nginx_guard.audit import audit
from nginx_guard.model import build, load_model
from nginx_guard.parser import ConfigFile, Loaded, parse_text
from nginx_guard.rules import all_findings

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"


def wrap(text: str) -> str:
    stripped = text.strip()
    if re.match(r"^(user|worker_processes|worker_rlimit_nofile|pid|error_log|events|http|stream)\b", stripped):
        return text
    if re.search(r"(^|[;{}\s])(server|upstream|map)\b[^{;]*\{", text) or re.search(r"^\s*stream\s*\{", text, re.MULTILINE):
        return "http {\n" + text + "\n}"
    if re.search(r"^\s*(listen|server_name|root|alias|index|location|error_page|ssl_\w+|client_max_body_size)\b",
                 text, re.MULTILINE):
        return "http {\nserver {\nlisten 80;\nserver_name t.test;\n" + text + "\n}\n}"
    return "http {\nserver {\nlisten 80;\nserver_name t.test;\n" + text + "\n}\n}"


def build_model(text: str, name: str = "test.conf", includes: bool = False):
    body = wrap(text)
    tree, errors = parse_text(body, name)
    loaded = Loaded(name, str(Path(name).parent), tree, [ConfigFile(name, body, tree)], [], list(errors))
    return build(loaded)


def audit_text(text: str):
    return audit(build_model(text))


def hits(text: str) -> set[str]:
    return {finding.rule for finding in all_findings(build_model(text))}


def rule_hits(text: str, rule: str) -> list:
    return [finding for finding in all_findings(build_model(text)) if finding.rule == rule]


def write_project(tmp_path: Path, files: dict[str, str]) -> Path:
    root = tmp_path / "site"
    root.mkdir(exist_ok=True)
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return root


@pytest.fixture
def example_before():
    return audit(load_model(EXAMPLES / "before" / "nginx.conf"))


@pytest.fixture
def example_after():
    return audit(load_model(EXAMPLES / "after" / "nginx.conf"))


def clean_config(extra: str = "") -> str:
    """모든 규칙을 통과하는 최소 설정 — 규칙 하나만 넣어 보기 위한 바탕."""
    return f"""
user nginx;
worker_processes auto;
worker_rlimit_nofile 8192;
error_log logs/error.log warn;
pid logs/nginx.pid;
events {{ worker_connections 2048; }}
http {{
    include mime.types;
    server_tokens off;
    resolver 127.0.0.53 valid=30s;
    keepalive_timeout 65;
    send_timeout 15s;
    access_log logs/access.log;
    gzip on;
    gzip_vary on;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_session_cache shared:SSL:10m;
    limit_req_zone $binary_remote_addr zone=auth:10m rate=10r/m;
    add_header X-Content-Type-Options nosniff always;
    server {{
        listen 443 ssl;
        server_name shop.test;
        ssl_certificate /etc/ssl/shop.pem;
        ssl_certificate_key /etc/ssl/shop.key;
        add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
        add_header X-Content-Type-Options nosniff always;
        location / {{ return 200 "ok"; }}
        {extra}
    }}
    server {{ listen 80; server_name shop.test; return 301 https://$host$request_uri; }}
}}
"""
