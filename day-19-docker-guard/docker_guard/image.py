"""이미지 tar 읽기 — `docker save` 형식과 OCI 레이아웃 둘 다.

읽는 것: manifest · config(Env·User·Cmd·Entrypoint·Labels) · 레이어 목록 · 각 레이어 안의 파일 ·
whiteout(.wh.) · history · rootfs.diff_ids(또는 OCI descriptor digest).

이것으로 알 수 있는 것: 최종 파일 시스템에 무엇이 있는지, **지웠지만 앞 레이어에 남은 파일**이
무엇인지, 레이어가 manifest 와 맞는지.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import posixpath
import tarfile
from pathlib import Path

from .model import GuardError, Image, Layer, LayerFile

MAX_LAYER_BYTES = 512 * 1024 * 1024
MAX_FILES = 300_000
CONTENT_LIMIT = 128 * 1024
CONTENT_FILES = 4000
TEXT_SUFFIXES = (".env", ".json", ".yaml", ".yml", ".toml", ".ini", ".conf", ".cfg",
                 ".txt", ".md", ".sh", ".py", ".js", ".ts", ".properties", ".xml",
                 ".pem", ".key", ".crt", ".npmrc", ".netrc", ".htpasswd", ".sql")


def _norm(name: str) -> str:
    text = name.replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    text = text.lstrip("/")
    text = posixpath.normpath(text) if text else ""
    return "" if text in {"", "."} else text


def _wants_content(path: str, size: int) -> bool:
    if size > CONTENT_LIMIT:
        return False
    base = posixpath.basename(path)
    if any(suffix in base for suffix in (".env", ".npmrc", ".pypirc", ".netrc",
                                          ".git-credentials", ".htpasswd", ".pem", ".key")):
        return True
    return path.endswith(TEXT_SUFFIXES)


def _layer_files(data: bytes, index: int, budget: list[int]) -> list[LayerFile]:
    files: list[LayerFile] = []
    stream: io.BufferedIOBase
    stream = io.BytesIO(data)
    try:
        try:
            tar = tarfile.open(fileobj=stream, mode="r:")
        except tarfile.ReadError:
            stream = io.BytesIO(gzip.decompress(data))
            tar = tarfile.open(fileobj=stream, mode="r:")
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise GuardError(f"레이어 {index} 를 tar 로 읽지 못했습니다: {exc}") from exc
    with tar:
        for member in tar:
            name = _norm(member.name)
            if not name:
                continue
            base = posixpath.basename(name)
            if base == ".wh..wh..opq":
                parent = posixpath.dirname(name)
                files.append(LayerFile(path=parent, whiteout="opaque", layer=index, is_dir=True))
                continue
            if base.startswith(".wh."):
                target = posixpath.join(posixpath.dirname(name), base[4:])
                files.append(LayerFile(path=target, whiteout="file", layer=index))
                continue
            item = LayerFile(path=name, size=member.size, mode=member.mode,
                             is_dir=member.isdir(), is_link=member.issym() or member.islnk(),
                             link_target=member.linkname or "", layer=index)
            if member.isfile() and budget[0] > 0 and _wants_content(name, member.size):
                try:
                    handle = tar.extractfile(member)
                    if handle is not None:
                        item.content = handle.read(CONTENT_LIMIT)
                        budget[0] -= 1
                except (tarfile.TarError, OSError):
                    item.content = None
            files.append(item)
    return files


def _config_fields(config: dict, img: Image) -> None:
    inner = config.get("config") or {}
    env_list = inner.get("Env") or []
    for entry in env_list:
        name, _, value = str(entry).partition("=")
        img.env[name] = value
    img.user = str(inner.get("User") or "")
    img.entrypoint = list(inner.get("Entrypoint") or [])
    img.cmd = list(inner.get("Cmd") or [])
    img.workdir = str(inner.get("WorkingDir") or "")
    img.exposed = list((inner.get("ExposedPorts") or {}).keys())
    img.labels = {str(k): str(v) for k, v in (inner.get("Labels") or {}).items()}
    img.history = list(config.get("history") or [])
    img.config = config


def _attach_history(img: Image, diff_ids: list[str]) -> None:
    non_empty = [h for h in img.history if not h.get("empty_layer")]
    for position, layer in enumerate(img.layers):
        if position < len(non_empty):
            layer.created_by = str(non_empty[position].get("created_by") or "")
    if diff_ids and len(diff_ids) == len(img.layers):
        matched = 0
        for layer, expected in zip(img.layers, diff_ids):
            if layer.digest and layer.digest == expected:
                matched += 1
        img.digest_checked = len(diff_ids)
        img.digest_matched = matched
        img.digest_ok = matched == len(diff_ids)
    elif img.digest_checked:
        img.digest_ok = img.digest_matched == img.digest_checked


def read_docker_save(tar: tarfile.TarFile, path: str) -> Image:
    try:
        manifest_member = tar.getmember("manifest.json")
    except KeyError as exc:
        raise GuardError("manifest.json 이 없습니다 — docker save 형식이 아닙니다") from exc
    manifest = json.loads(tar.extractfile(manifest_member).read().decode("utf-8"))
    if not manifest:
        raise GuardError("manifest.json 이 비어 있습니다")
    entry = manifest[0]
    img = Image(path=path, format="docker-save", tags=list(entry.get("RepoTags") or []))
    config_path = entry.get("Config") or ""
    config: dict = {}
    if config_path:
        try:
            config = json.loads(tar.extractfile(tar.getmember(config_path)).read().decode("utf-8"))
        except (KeyError, json.JSONDecodeError) as exc:
            img.notes.append(f"config {config_path} 를 읽지 못했습니다: {exc}")
    _config_fields(config, img)
    diff_ids = list((config.get("rootfs") or {}).get("diff_ids") or [])
    budget = [CONTENT_FILES]
    for index, layer_path in enumerate(entry.get("Layers") or []):
        try:
            member = tar.getmember(layer_path)
        except KeyError:
            img.notes.append(f"레이어 {layer_path} 가 tar 안에 없습니다")
            continue
        if member.size > MAX_LAYER_BYTES:
            img.notes.append(f"레이어 {index} 가 {member.size}바이트 — 읽지 않았습니다")
            continue
        handle = tar.extractfile(member)
        if handle is None:
            continue
        data = handle.read()
        layer = Layer(index=index, size=member.size,
                      digest="sha256:" + hashlib.sha256(data).hexdigest())
        layer.files = _layer_files(data, index, budget)
        img.layers.append(layer)
        img.total_size += member.size
    _attach_history(img, diff_ids)
    if not diff_ids:
        img.notes.append("rootfs.diff_ids 가 없어 레이어 다이제스트를 대조하지 못했습니다")
    return img


def read_oci(tar: tarfile.TarFile, path: str) -> Image:
    index_data = json.loads(tar.extractfile(tar.getmember("index.json")).read().decode("utf-8"))
    descriptors = index_data.get("manifests") or []
    if not descriptors:
        raise GuardError("index.json 에 이미지가 없습니다")
    img = Image(path=path, format="oci")
    descriptor = descriptors[0]
    if descriptor.get("annotations", {}).get("org.opencontainers.image.ref.name"):
        img.tags.append(descriptor["annotations"]["org.opencontainers.image.ref.name"])

    def blob(name: str) -> bytes:
        member = tar.getmember(name)
        handle = tar.extractfile(member)
        if handle is None:
            raise GuardError(f"{name} 를 읽지 못했습니다")
        return handle.read()

    manifest_digest = descriptor.get("digest", "")
    if manifest_digest:
        img.manifest_digests.append(manifest_digest)
    manifest = json.loads(blob(_blob_path(manifest_digest)).decode("utf-8"))
    config_digest = (manifest.get("config") or {}).get("digest", "")
    if config_digest:
        config = json.loads(blob(_blob_path(config_digest)).decode("utf-8"))
        _config_fields(config, img)
    budget = [CONTENT_FILES]
    for index, layer_desc in enumerate(manifest.get("layers") or []):
        digest = layer_desc.get("digest", "")
        name = _blob_path(digest)
        try:
            data = blob(name)
        except KeyError:
            img.notes.append(f"레이어 {digest} 가 tar 안에 없습니다")
            continue
        computed = "sha256:" + hashlib.sha256(data).hexdigest()
        img.digest_checked += 1
        if computed == digest:
            img.digest_matched += 1
        layer = Layer(index=index, digest=computed, size=len(data))
        raw = data
        if data[:2] == b"\x1f\x8b":
            try:
                raw = gzip.decompress(data)
            except OSError:
                raw = data
        layer.files = _layer_files(raw, index, budget)
        img.layers.append(layer)
        img.total_size += len(data)
    img.digest_ok = img.digest_checked > 0 and img.digest_matched == img.digest_checked
    _attach_history(img, [])
    return img


def _blob_path(digest: str) -> str:
    algorithm, _, value = digest.partition(":")
    return f"blobs/{algorithm}/{value}"


def read_image(path: str | Path) -> Image:
    p = Path(path)
    if not p.exists():
        raise GuardError(f"{p} 가 없습니다")
    if p.is_dir():
        raise GuardError(f"{p} 는 폴더입니다 — 이미지 tar 파일을 주세요")
    try:
        tar = tarfile.open(p, mode="r:*")
    except (tarfile.TarError, OSError) as exc:
        raise GuardError(f"{p} 를 tar 로 열지 못했습니다: {exc}") from exc
    with tar:
        names = set(tar.getnames())
        if "manifest.json" in names:
            img = read_docker_save(tar, str(p))
        elif "index.json" in names:
            img = read_oci(tar, str(p))
        else:
            raise GuardError("manifest.json 도 index.json 도 없습니다 — 이미지 tar 가 아닙니다")
    if img.digest_ok is None:
        img.digest_ok = None
    return img


def summarise(img: Image) -> str:
    bits = [f"{img.filename()} — {img.format}"]
    if img.tags:
        bits.append(img.tags[0])
    bits.append(f"레이어 {len(img.layers)} · {img.total_size / 1024 / 1024:.1f}MB")
    bits.append(f"User {img.user or '(비어 있음=root)'}")
    bits.append(f"파일 {len(img.final_files())}")
    return " · ".join(bits)
