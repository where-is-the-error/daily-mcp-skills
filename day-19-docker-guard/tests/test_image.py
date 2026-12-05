"""이미지 tar 읽기 — 레이어·whiteout·설정·다이제스트·OCI."""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import tarfile
from pathlib import Path

import pytest

from docker_guard.image import read_image
from docker_guard.model import GuardError

from conftest import make_image


def test_reads_docker_save(tmp_path):
    path = make_image(tmp_path / "img.tar", [[("app/a.txt", b"hi")]], env={"A": "1"},
                      user="10001", tags=["demo:1"])
    img = read_image(path)
    assert img.format == "docker-save"
    assert img.tags == ["demo:1"]
    assert img.user == "10001"
    assert img.env == {"A": "1"}
    assert len(img.layers) == 1
    assert "app/a.txt" in img.final_files()


def test_total_size_is_sum_of_layers(tmp_path):
    path = make_image(tmp_path / "img.tar", [[("a.txt", b"x" * 100)]])
    img = read_image(path)
    assert img.total_size >= 100


def test_digest_matches_diff_ids(tmp_path):
    path = make_image(tmp_path / "img.tar", [[("a.txt", b"1")], [("b.txt", b"2")]])
    img = read_image(path)
    assert img.digest_ok is True
    assert (img.digest_checked, img.digest_matched) == (2, 2)


def test_digest_mismatch_is_detected(tmp_path):
    path = make_image(tmp_path / "img.tar", [[("a.txt", b"1")]], break_digest=True)
    img = read_image(path)
    assert img.digest_ok is False


def test_whiteout_removes_from_final_filesystem(tmp_path):
    path = make_image(tmp_path / "img.tar", [
        [("app/secret.txt", b"top secret"), ("app/keep.txt", b"ok")],
        [("app/.wh.secret.txt", b"")],
    ])
    img = read_image(path)
    final = img.final_files()
    assert "app/keep.txt" in final
    assert "app/secret.txt" not in final
    blobs = img.all_blobs()
    assert "app/secret.txt" in blobs
    assert blobs["app/secret.txt"][0].content == b"top secret"


def test_opaque_whiteout_clears_directory(tmp_path):
    path = make_image(tmp_path / "img.tar", [
        [("app/old.txt", b"old"), ("app/sub/x.txt", b"x")],
        [("app/.wh..wh..opq", b""), ("app/new.txt", b"new")],
    ])
    img = read_image(path)
    final = img.final_files()
    assert "app/new.txt" in final
    assert "app/old.txt" not in final
    assert "app/sub/x.txt" not in final


def test_symlink_is_recorded(tmp_path):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as inner:
        info = tarfile.TarInfo("app/link")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        inner.addfile(info)
    layer = buffer.getvalue()
    # make_image 는 일반 파일만 넣으므로 직접 tar 를 만든다
    diff = "sha256:" + hashlib.sha256(layer).hexdigest()
    config = {"config": {}, "rootfs": {"diff_ids": [diff]},
              "history": [{"created_by": "x", "empty_layer": False}]}
    with tarfile.open(tmp_path / "sym.tar", "w") as tar:
        for name, data in {
            "config.json": json.dumps(config).encode(),
            "layer0/layer.tar": layer,
            "manifest.json": json.dumps([{"Config": "config.json", "RepoTags": ["t:1"],
                                          "Layers": ["layer0/layer.tar"]}]).encode(),
        }.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    img = read_image(tmp_path / "sym.tar")
    item = img.final_files()["app/link"]
    assert item.is_link
    assert item.link_target == "/etc/passwd"


def test_gzip_layer_is_read(tmp_path):
    path = make_image(tmp_path / "img.tar", [[("a.txt", b"hello")]], gzip_layers=True)
    img = read_image(path)
    assert "a.txt" in img.final_files()


def test_history_attached_to_layers(tmp_path):
    path = make_image(tmp_path / "img.tar", [[("a.txt", b"1")], [("b.txt", b"2")]],
                      history=["RUN pip install secret", "RUN rm -rf /tmp"])
    img = read_image(path)
    assert img.layers[0].created_by == "RUN pip install secret"


def test_empty_tar_is_refused(tmp_path):
    with tarfile.open(tmp_path / "empty.tar", "w") as tar:
        info = tarfile.TarInfo("readme.txt")
        info.size = 1
        tar.addfile(info, io.BytesIO(b"x"))
    with pytest.raises(GuardError):
        read_image(tmp_path / "empty.tar")


def test_missing_file_is_refused(tmp_path):
    with pytest.raises(GuardError):
        read_image(tmp_path / "nope.tar")


def test_directory_is_refused(tmp_path):
    with pytest.raises(GuardError):
        read_image(tmp_path)


def test_content_is_read_for_text_files(tmp_path):
    path = make_image(tmp_path / "img.tar", [[("app/.env", b"API_KEY=abcd1234\n")]])
    img = read_image(path)
    assert img.final_files()["app/.env"].content == b"API_KEY=abcd1234\n"


def test_large_file_content_not_read(tmp_path):
    path = make_image(tmp_path / "img.tar", [[("app/big.txt", b"x" * 200_000)]])
    img = read_image(path)
    assert img.final_files()["app/big.txt"].content is None


def _oci_image(tmp_path: Path) -> Path:
    layer_buffer = io.BytesIO()
    with tarfile.open(fileobj=layer_buffer, mode="w") as inner:
        info = tarfile.TarInfo("app/index.js")
        info.size = 2
        inner.addfile(info, io.BytesIO(b"hi"))
    raw = layer_buffer.getvalue()
    compressed = gzip.compress(raw)
    layer_digest = "sha256:" + hashlib.sha256(compressed).hexdigest()
    config = {"config": {"User": "1000", "Env": ["A=1"]}, "rootfs": {"diff_ids": []},
              "history": [{"created_by": "COPY app", "empty_layer": False}]}
    config_bytes = json.dumps(config).encode()
    config_digest = "sha256:" + hashlib.sha256(config_bytes).hexdigest()
    manifest = {"schemaVersion": 2,
                "config": {"mediaType": "application/vnd.oci.image.config.v1+json",
                           "digest": config_digest, "size": len(config_bytes)},
                "layers": [{"mediaType": "application/vnd.oci.image.layer.v1.tar+gzip",
                            "digest": layer_digest, "size": len(compressed)}]}
    manifest_bytes = json.dumps(manifest).encode()
    manifest_digest = "sha256:" + hashlib.sha256(manifest_bytes).hexdigest()
    index = {"schemaVersion": 2, "manifests": [
        {"mediaType": "application/vnd.oci.image.manifest.v1+json",
         "digest": manifest_digest, "size": len(manifest_bytes),
         "annotations": {"org.opencontainers.image.ref.name": "oci:1"}}]}
    path = tmp_path / "oci.tar"
    with tarfile.open(path, "w") as tar:
        for name, data in {
            "index.json": json.dumps(index).encode(),
            f"blobs/sha256/{manifest_digest.split(':')[1]}": manifest_bytes,
            f"blobs/sha256/{config_digest.split(':')[1]}": config_bytes,
            f"blobs/sha256/{layer_digest.split(':')[1]}": compressed,
        }.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return path


def test_reads_oci_layout(tmp_path):
    img = read_image(_oci_image(tmp_path))
    assert img.format == "oci"
    assert img.user == "1000"
    assert img.env == {"A": "1"}
    assert img.digest_ok is True
    assert "app/index.js" in img.final_files()
    assert img.tags == ["oci:1"]


def test_oci_digest_mismatch(tmp_path):
    path = _oci_image(tmp_path)
    # blob 하나를 바꿔치기한다
    with tarfile.open(path) as tar:
        members = {m.name: tar.extractfile(m).read() for m in tar.getmembers()}
    changed = dict(members)
    layer_name = next(name for name, data in changed.items()
                      if name.startswith("blobs/sha256/") and data[:2] == b"\x1f\x8b")
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as inner:
        info = tarfile.TarInfo("app/other.js")
        info.size = 5
        inner.addfile(info, io.BytesIO(b"other"))
    changed[layer_name] = gzip.compress(buffer.getvalue())
    with tarfile.open(path, "w") as tar:
        for name, data in changed.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    img = read_image(path)
    assert img.digest_ok is False
