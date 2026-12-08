#!/usr/bin/env python3
"""공개 저장소의 nginx 설정을 모은다 — 실측용 코퍼스.

    python3 tools/fetch_corpus.py

`TARGETS` 는 실제 공개 저장소의 nginx 설정 파일이다(2026-12-08 확인). 각 파일은
`raw.githubusercontent.com/.../HEAD/...` 에서 받아 `work/corpus/` 에 저장하고,
`work/corpus/index.json` 에 저장소·경로·sha256·바이트를 남긴다.

왜 고정 목록인가: 검색 결과는 매일 바뀐다. 실측 수치를 다시 만들 수 있도록
"어느 저장소의 어느 파일"을 코드에 적어 둔다. `include` 는 펼치지 않는다 —
그 저장소 안의 다른 파일이라, 우리가 가진 것은 이 파일 하나뿐이다.
"""

from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "work" / "corpus"

# (저장소, 경로) — 공개 저장소의 실제 설정 파일. 라이선스는 각 저장소를 따른다.
TARGETS: list[tuple[str, str]] = [
    ("flarum/flarum", ".nginx.conf"),
    ("tastyigniter/TastyIgniter", ".nginx.conf"),
    ("fossar/selfoss", ".nginx.conf"),
    ("Cloud-CV/Fabrik", "ide_nginx.conf"),
    ("Verytops/verydows", "NGINX.conf"),
    ("zdhxiong/mdclub", ".nginx.conf"),
    ("sergejey/majordomo", "nginx.conf.sample"),
    ("CivilHub/CivilHub", "places_nginx.conf"),
    ("itimor/one-workflow", "oms_nginx.conf"),
    ("clue/docker-ttrss", "ttrss.nginx.conf"),
    ("magfest/ubersystem", "dev-nginx.conf"),
    ("kaienkira/acme-client-quick", "cert-nginx.conf"),
    ("waterholeforum/waterhole", ".nginx.conf"),
    ("SemanticComputing/sampo-ui", "combo-nginx.conf"),
    ("TEIC/romajs", "docker-nginx.conf"),
    ("parpalak/i.upmath.me", "nginx.conf.dist"),
    ("Kholid060/MkDown2", "prod_nginx.conf"),
    ("jhuapl-boss/boss", "boss_nginx.conf"),
    ("zlyyyy/bilibili-vue", "vhost.nginx.conf"),
    ("yybawang/Adoc", "adoc_nginx.conf"),
    ("gopavasanth/video-cut-tool", ".nginx.conf"),
    ("Kompakkt/Repo", ".nginx.conf"),
    ("pclubiitk/puppy-love", "puppy.nginx.conf"),
    ("healthlocker/healthlocker", "nginx.config"),
    ("huntwelch/MongoBot", "sample.nginx.conf"),
    ("Ballsdex-Team/BallsDex-DiscordBot", "bd-nginx.conf"),
    ("wednesday-solutions/react-template", "app/.nginx.conf"),
    ("discourse/discourse", "config/nginx.sample.conf"),
    ("mastodon/mastodon", "dist/nginx.conf"),
    ("langgenius/dify", "docker/nginx/conf.d/default.conf.template"),
    ("langgenius/dify", "docker/nginx/proxy.conf.template"),
    ("langgenius/dify", "docker/nginx/nginx.conf.template"),
    ("chatwoot/chatwoot", "deployment/nginx_chatwoot.conf"),
    ("grafana/grafana", "devenv/docker/blocks/auth/nginx_proxy/nginx.conf"),
    ("grafana/grafana", "devenv/docker/blocks/auth/nginx_proxy/nginx_serve_from_sub_path.conf"),
    ("makeplane/plane", "apps/space/nginx/nginx.conf"),
    ("nextcloud/docker", ".examples/docker-compose/insecure/mariadb/fpm/web/nginx.conf"),
    ("n8n-io/n8n", "packages/quality/efficiency/scale/benchmark/scripts/n8n-setups/scaling-multi-main/nginx.conf"),
    ("tooljet/tooljet", "frontend/config/nginx.conf.template"),
    ("nginx/nginx-quic-qns", "nginx.conf.http3"),
]


def fetch(repo: str, path: str, retries: int = 2) -> bytes:
    url = f"https://raw.githubusercontent.com/{repo}/HEAD/{path}"
    last: Exception | None = None
    for _ in range(retries + 1):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "nginx-guard-corpus/0.1"})
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.read()
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
            last = exc
            time.sleep(0.6)
    raise RuntimeError(f"{repo}/{path}: {last}")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    index: list[dict] = []
    errors: list[str] = []
    for repo, path in TARGETS:
        slug = repo.replace("/", "__")
        target = OUT / slug / Path(path).name
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            data = fetch(repo, path)
        except RuntimeError as exc:
            errors.append(str(exc))
            print(f"✗ {repo}/{path} — {exc}")
            continue
        if len(data) > 300_000:
            errors.append(f"{repo}/{path}: {len(data)} bytes — 너무 큼")
            print(f"- {repo}/{path} — {len(data)} bytes (건너뜀)")
            continue
        target.write_bytes(data)
        index.append({
            "repo": repo, "path": path, "file": str(target.relative_to(ROOT)),
            "url": f"https://github.com/{repo}/blob/HEAD/{path}",
            "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()[:16],
        })
        print(f"✓ {repo}/{path} — {len(data)} bytes")
        time.sleep(0.15)
    (OUT / "index.json").write_text(json.dumps(
        {"targets": len(TARGETS), "files": index, "errors": errors},
        ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n파일 {len(index)}/{len(TARGETS)} · 저장소 {len({row['repo'] for row in index})}")
    return 0 if index else 1


if __name__ == "__main__":
    raise SystemExit(main())
