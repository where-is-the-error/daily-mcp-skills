"""테스트 도우미.

여기 나오는 Dockerfile·비밀값은 전부 테스트용으로 지어낸 것이다.
토큰 모양도 가짜다 (`ghp_` 뒤는 x, `AKIA` 뒤는 A).
"""

from __future__ import annotations

import os
import tarfile
from pathlib import Path

import pytest

from docker_guard import rules as rulesmod
from docker_guard.audit import Audit, audit_context, audit_dockerfile, audit_image
from docker_guard.dockerfile import parse_text
from docker_guard.ignore import scan_context
from docker_guard.model import Context, Dockerfile


def dockerfile(text: str, path: str = "Dockerfile") -> Dockerfile:
    return parse_text(text, path)


def audit(text: str, path: str = "Dockerfile", context: Context | None = None) -> Audit:
    return audit_dockerfile(parse_text(text, path), context)


def ids(result: Audit) -> set[str]:
    return {finding.rule.id for finding in result.findings}


def severities(result: Audit, rule_id: str) -> list[str]:
    return [f.severity for f in result.findings if f.rule.id == rule_id]


def finding(result: Audit, rule_id: str):
    for item in result.findings:
        if item.rule.id == rule_id:
            return item
    raise AssertionError(f"{rule_id} 가 걸리지 않았습니다: {sorted(ids(result))}")


def not_found(result: Audit, rule_id: str) -> None:
    assert rule_id not in ids(result), f"{rule_id} 가 걸렸습니다: {finding(result, rule_id).detail}"


@pytest.fixture
def context(tmp_path: Path):
    """간단한 컨텍스트 — 비밀 파일·부산물·.git 이 섞여 있다."""
    def build(patterns: str | None = None, files: dict[str, str] | None = None,
              sizes: dict[str, int] | None = None) -> Context:
        root = tmp_path / "ctx"
        root.mkdir(parents=True, exist_ok=True)
        payload = {
            "Dockerfile": "FROM alpine:3.20\nCOPY . .\n",
            "src/app.py": "print('hi')\n",
            "requirements.txt": "flask==3.0.0\n",
            ".env": "DEBUG=1\nDATABASE_PASSWORD=hunter2-not-real\n",
            "id_rsa": "-----BEGIN OPENSSH PRIVATE KEY-----\nAAAA\n",
            ".git/config": "[remote]\n\turl = https://example.com/repo.git\n",
            "node_modules/left-pad/index.js": "module.exports = 1\n",
        }
        payload.update(files or {})
        for name, text in payload.items():
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        for name, size in (sizes or {}).items():
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"x" * size)
        if patterns is not None:
            (root / ".dockerignore").write_text(patterns, encoding="utf-8")
        return scan_context(root)

    return build


def write_tar(path: Path, entries: list[tuple[str, bytes | None]], mode: int = 0o644) -> Path:
    """{이름: 내용} 목록으로 tar 하나 (None 이면 디렉터리)."""
    with tarfile.open(path, "w") as tar:
        for name, data in entries:
            info = tarfile.TarInfo(name)
            info.mode = mode
            if data is None:
                info.type = tarfile.DIRTYPE
                tar.addfile(info)
            else:
                info.size = len(data)
                tar.addfile(info, __import__("io").BytesIO(data))
    return path


def make_image(path: Path, layers: list[list[tuple[str, bytes | None]]],
               *, env: dict[str, str] | None = None, user: str = "",
               history: list[str] | None = None, tags: list[str] | None = None,
               break_digest: bool = False, cmd: list[str] | None = None,
               gzip_layers: bool = False, mode: int = 0o644) -> Path:
    """docker save 형식 이미지 tar 하나 — 레이어 내용을 그대로 넣는다."""
    import gzip
    import hashlib
    import io
    import json

    layer_blobs: list[bytes] = []
    for entries in layers:
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w") as inner:
            for name, data in entries:
                info = tarfile.TarInfo(name)
                info.mode = mode
                if data is None:
                    info.type = tarfile.DIRTYPE
                    inner.addfile(info)
                else:
                    info.size = len(data)
                    inner.addfile(info, io.BytesIO(data))
        layer_blobs.append(buffer.getvalue())
    diff_ids = ["sha256:" + hashlib.sha256(blob).hexdigest() for blob in layer_blobs]
    if break_digest:
        diff_ids[0] = "sha256:" + "0" * 64
    config = {
        "architecture": "amd64", "os": "linux",
        "config": {"Env": [f"{k}={v}" for k, v in (env or {}).items()],
                   "User": user, "Cmd": cmd or [], "Entrypoint": [],
                   "WorkingDir": "/app", "Labels": {"org.opencontainers.image.title": "test"}},
        "rootfs": {"type": "layers", "diff_ids": diff_ids},
        "history": [{"created_by": text, "empty_layer": False}
                    for text in (history or ["/bin/sh -c #(nop) ADD file"] * len(layers))],
    }
    config_bytes = json.dumps(config).encode("utf-8")
    with tarfile.open(path, "w") as tar:
        def add(name: str, data: bytes) -> None:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))

        add("config.json", config_bytes)
        members = []
        for index, blob in enumerate(layer_blobs):
            if gzip_layers:
                blob = gzip.compress(blob)
            name = f"layer{index}/layer.tar"
            add(name, blob)
            members.append(name)
        manifest = [{"Config": "config.json", "RepoTags": tags or ["test:latest"], "Layers": members}]
        add("manifest.json", json.dumps(manifest).encode("utf-8"))
    return path
