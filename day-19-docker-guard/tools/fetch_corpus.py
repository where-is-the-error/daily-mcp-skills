#!/usr/bin/env python3
"""공개 저장소에서 Dockerfile 을 모은다 — 실측용. 저장소에는 넣지 않는다.

    python3 tools/fetch_corpus.py --out /workspace/.tmp-day19/corpus

GitHub 코드 검색(`gh api search/code`)으로 경로만 찾고, 파일은 raw.githubusercontent.com 에서 받는다.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from urllib.request import urlopen

REPOS = [
    # self-hosted 앱 (실제로 배포하는 이미지를 만드는 곳)
    "n8n-io/n8n", "immich-app/immich", "outline/outline", "ghost/Ghost",
    "grafana/grafana", "prometheus/prometheus", "go-gitea/gitea", "minio/minio",
    "dani-garcia/vaultwarden", "louislam/uptime-kuma", "appwrite/appwrite",
    "directus/directus", "strapi/strapi", "metabase/metabase", "nocodb/nocodb",
    "mattermost/mattermost", "apache/superset", "keycloak/keycloak",
    # 도구·샘플
    "docker/awesome-compose", "docker-library/official-images",
    "nodejs/docker-node", "python/cpython", "traefik/traefik",
]


def gh_json(args: list[str]) -> dict:
    out = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip() or "gh 실패")
    return json.loads(out.stdout or "{}")


def search(repo: str, filename: str) -> list[str]:
    data = gh_json(["api", "-X", "GET", "search/code", "-f",
                    f"q=filename:{filename} repo:{repo}", "-f", "per_page=100"])
    return [item["path"] for item in data.get("items", [])]


def default_branch(repo: str) -> str:
    return gh_json(["api", f"repos/{repo}", "--jq", "{b: .default_branch}"]).get("b", "main")


def fetch(repo: str, branch: str, path: str) -> bytes | None:
    url = f"https://raw.githubusercontent.com/{repo}/{branch}/{path}"
    try:
        with urlopen(url, timeout=60) as response:
            return response.read()
    except Exception:
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="/workspace/.tmp-day19/corpus")
    parser.add_argument("--limit-per-repo", type=int, default=25)
    args = parser.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    index: list[dict] = []
    for repo in REPOS:
        try:
            branch = default_branch(repo)
        except Exception as exc:
            print(f"· {repo}: 브랜치를 못 읽음 ({exc})", file=sys.stderr)
            continue
        try:
            paths = search(repo, "Dockerfile")
        except Exception as exc:
            print(f"· {repo}: 검색 실패 ({exc})", file=sys.stderr)
            continue
        # 이름이 정확히 Dockerfile 이거나 Dockerfile.* 인 것만
        names = [p for p in paths if Path(p).name == "Dockerfile" or Path(p).name.startswith("Dockerfile.")]
        names = names[: args.limit_per_repo]
        ignored = set(search(repo, ".dockerignore")) if names else set()
        for path in names:
            data = fetch(repo, branch, path)
            if data is None:
                continue
            target = out / repo / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            index.append({"repo": repo, "path": path, "bytes": len(data), "branch": branch})
        for path in sorted(ignored):
            data = fetch(repo, branch, path)
            if data is None:
                continue
            target = out / repo / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        print(f"{repo}: Dockerfile {len(names)}개 · .dockerignore {len(ignored)}개")
    (out / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"합계 {len(index)}개 → {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
