#!/usr/bin/env python3
"""레지스트리에서 공개 이미지를 받아 `docker save` 모양 tar 로 만든다 — 실측용.

    python3 tools/pull_image.py alpine:3.20 --out /workspace/.tmp-day19/images

도커 데몬 없이 registry v2 API 만 쓴다. 레이어는 압축을 풀어 layer.tar 로 넣고,
manifest.json/config.json 을 docker save 와 같은 모양으로 만든다.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import tarfile
import urllib.request
from pathlib import Path

ACCEPT = ", ".join([
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
])


def token(repo: str) -> str:
    url = f"https://auth.docker.io/token?service=registry.docker.io&scope=repository:{repo}:pull"
    with urllib.request.urlopen(url, timeout=60) as response:
        return json.load(response)["token"]


def get(url: str, bearer: str, accept: str = ACCEPT) -> bytes:
    request = urllib.request.Request(url)
    request.add_header("Authorization", f"Bearer {bearer}")
    request.add_header("Accept", accept)
    with urllib.request.urlopen(request, timeout=120) as response:
        return response.read()


def pull(image: str, out_dir: Path, platform: str = "linux/amd64") -> Path:
    name, _, tag = image.partition(":")
    tag = tag or "latest"
    repo = name if "/" in name else f"library/{name}"
    bearer = token(repo)
    manifest_bytes = get(f"https://registry-1.docker.io/v2/{repo}/manifests/{tag}", bearer)
    manifest = json.loads(manifest_bytes)
    if "manifests" in manifest:            # 멀티 아키텍처 → 원하는 플랫폼 고르기
        chosen = next((item for item in manifest["manifests"]
                       if item.get("platform", {}).get("os") == platform.split("/")[0]
                       and item["platform"].get("architecture") == platform.split("/")[1]), None)
        if chosen is None:
            raise SystemExit(f"{image} 에 {platform} 가 없습니다")
        manifest_bytes = get(f"https://registry-1.docker.io/v2/{repo}/manifests/{chosen['digest']}",
                             bearer)
        manifest = json.loads(manifest_bytes)
    config_digest = manifest["config"]["digest"]
    config = json.loads(get(f"https://registry-1.docker.io/v2/{repo}/blobs/{config_digest}", bearer))
    layers = []
    for item in manifest["layers"]:
        blob = get(f"https://registry-1.docker.io/v2/{repo}/blobs/{item['digest']}", bearer)
        if blob[:2] == b"\x1f\x8b":
            import gzip
            blob = gzip.decompress(blob)
        layers.append(blob)
    # config 의 diff_ids 와 실제 레이어 해시를 대조 (우리가 만든 tar 가 맞는지)
    diff_ids = (config.get("rootfs") or {}).get("diff_ids") or []
    for index, blob in enumerate(layers):
        digest = "sha256:" + hashlib.sha256(blob).hexdigest()
        if diff_ids and diff_ids[index] != digest:
            raise SystemExit(f"레이어 {index} 해시가 diff_ids 와 다릅니다")
    out_dir.mkdir(parents=True, exist_ok=True)
    safe = image.replace("/", "_").replace(":", "_")
    path = out_dir / f"{safe}.tar"
    with tarfile.open(path, "w") as tar:
        def add(member_name: str, data: bytes) -> None:
            info = tarfile.TarInfo(member_name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))

        add("config.json", json.dumps(config).encode("utf-8"))
        members = []
        for index, blob in enumerate(layers):
            member = f"{hashlib.sha256(blob).hexdigest()}/layer.tar"
            add(member, blob)
            members.append(member)
        add("manifest.json", json.dumps([{"Config": "config.json", "RepoTags": [image],
                                          "Layers": members}]).encode("utf-8"))
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("images", nargs="+")
    parser.add_argument("--out", default="/workspace/.tmp-day19/images")
    args = parser.parse_args(argv)
    for image in args.images:
        path = pull(image, Path(args.out))
        print(path, f"{path.stat().st_size / 1048576:.1f}MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
