#!/usr/bin/env python3
"""공개 이미지를 실제로 재 본다 — 저장소에는 이미지를 넣지 않는다.

    python3 tools/pull_image.py alpine:3.20 python:3.12-slim
    python3 tools/image_probe.py --dir /workspace/.tmp-day19/images

내는 것: 레이어·크기·파일·다이제스트 대조·지웠지만 남은 파일·비밀 후보·판정·시간.
그리고 '지운 비밀'을 심은 이미지를 하나 만들어, 정말 꺼낼 수 있는지 증명한다.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import tarfile
import time
from pathlib import Path

from docker_guard import ignore as ignoremod
from docker_guard.audit import audit_image
from docker_guard.image import read_image


def build_deleted_secret_image(path: Path) -> None:
    """레이어 1 에서 .env 를 만들고, 레이어 2 에서 지운 이미지 (docker save 형식)."""
    import gzip

    def layer(entries: list[tuple[str, bytes | None]]) -> bytes:
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w") as tar:
            for name, data in entries:
                info = tarfile.TarInfo(name)
                if data is None:
                    info.type = tarfile.DIRTYPE
                    tar.addfile(info)
                else:
                    info.size = len(data)
                    tar.addfile(info, io.BytesIO(data))
        return buffer.getvalue()

    first = layer([("app/", None), ("app/server.js", b"console.log(1)\n"),
                   ("app/.env", b"NODE_ENV=production\nDATABASE_PASSWORD=hunter2-not-real\n")])
    second = layer([("app/.wh..env", b"")])
    diff_ids = ["sha256:" + hashlib.sha256(first).hexdigest(),
                "sha256:" + hashlib.sha256(second).hexdigest()]
    config = {
        "architecture": "amd64", "os": "linux",
        "config": {"Env": ["NODE_ENV=production"], "User": "1000", "Cmd": ["node", "app/server.js"],
                   "WorkingDir": "/app"},
        "rootfs": {"type": "layers", "diff_ids": diff_ids},
        "history": [{"created_by": "COPY app /app", "empty_layer": False},
                    {"created_by": "RUN rm -f /app/.env", "empty_layer": False}],
    }
    with tarfile.open(path, "w") as tar:
        def add(name: str, data: bytes) -> None:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))

        add("config.json", json.dumps(config).encode())
        add("l1/layer.tar", first)
        add("l2/layer.tar", second)
        add("manifest.json", json.dumps([{"Config": "config.json", "RepoTags": ["demo:deleted"],
                                          "Layers": ["l1/layer.tar", "l2/layer.tar"]}]).encode())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", default="/workspace/.tmp-day19/images")
    parser.add_argument("--json", default="")
    args = parser.parse_args(argv)
    folder = Path(args.dir)
    tars = sorted(folder.glob("*.tar"))
    if not tars:
        raise SystemExit(f"{folder} 에 이미지 tar 가 없습니다 — tools/pull_image.py 로 받으세요")
    rows = []
    print(f"{'이미지':<26} {'레이어':>4} {'크기':>8} {'파일':>6} {'지운 파일':>7} "
          f"{'비밀 이름':>6} {'다이제스트':>8} {'판정':>4} {'시간':>7}")
    for path in tars:
        started = time.perf_counter()
        img = read_image(path)
        audit = audit_image(img)
        elapsed = (time.perf_counter() - started) * 1000
        final = img.final_files()
        deleted = [name for name, copies in img.all_blobs().items() if name not in final]
        from docker_guard.rules import _image_secret_label
        secret_names = sum(1 for name, item in final.items() if _image_secret_label(name, item))
        rows.append({
            "image": path.name, "layers": len(img.layers), "bytes": img.total_size,
            "files": len(final), "deleted": len(deleted),
            "secret_names": secret_names, "tags": img.tags,
            "digest": f"{img.digest_matched}/{img.digest_checked}",
            "verdict": audit.verdict(), "score": audit.score(),
            "ms": round(elapsed, 1),
            "deleted_sample": sorted(deleted)[:6],
        })
        print(f"{path.stem:<26} {len(img.layers):>4} {img.total_size / 1048576:>7.1f}M "
              f"{len(final):>6,} {len(deleted):>7,} {secret_names:>6} "
              f"{img.digest_matched}/{img.digest_checked:>3} {audit.verdict():>4} {elapsed:>6.0f}ms")
    print()
    print("지운 파일 예 (앞 레이어에 남아 있는 것)")
    for row in rows:
        if row["deleted_sample"]:
            print(f"  {row['image']}: " + ", ".join(row["deleted_sample"][:4]))
    print()
    demo = folder / "demo-deleted-secret.tar"
    build_deleted_secret_image(demo)
    img = read_image(demo)
    audit = audit_image(img)
    print(f"합성 이미지 {demo.name}: 최종 파일 시스템에 .env 없음 "
          f"({'.env' not in img.final_files()}) · all_blobs 에 있음 "
          f"({'app/.env' in img.all_blobs()})")
    blob = img.all_blobs()["app/.env"][0]
    print(f"  레이어 {blob.layer} 의 내용 {len(blob.content or b'')}바이트 · "
          f"sha256 {hashlib.sha256(blob.content or b'').hexdigest()[:16]}… — 꺼낼 수 있습니다")
    print(f"  판정 {audit.verdict()} · 점수 {audit.score()} · 걸린 규칙 "
          f"{sorted({f.rule.id for f in audit.findings})}")
    if args.json:
        Path(args.json).write_text(json.dumps({"rows": rows,
                                               "demo": {"verdict": audit.verdict(),
                                                        "score": audit.score(),
                                                        "recoverable": blob.content is not None}},
                                              ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
