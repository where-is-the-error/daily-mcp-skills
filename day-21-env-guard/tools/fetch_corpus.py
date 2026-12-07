#!/usr/bin/env python3
"""공개 저장소에서 `.env.example` 계열 파일만 받아 온다 (저장소에는 넣지 않는다).

    python3 tools/fetch_corpus.py            # 받아서 work/corpus/index.json

- 인기 저장소는 이름으로 후보 경로를 시도한다 (없으면 404 — 그 사실을 남긴다).
- 작은 저장소는 GitHub 코드 검색에서 골라 통째로 받는다 (교차 검증용).
- 파일 내용은 work/ 아래에만 쓰고, 지표만 저장소에 옮긴다.
"""

from __future__ import annotations

import base64
import json
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

WORK = Path(__file__).resolve().parent.parent / "work"
CORPUS = WORK / "corpus"
REPOS = WORK / "repos"

POPULAR = [
    "supabase/supabase", "calcom/cal.com", "n8n-io/n8n", "PostHog/posthog", "medusajs/medusa",
    "directus/directus", "immich-app/immich", "outline/outline", "chatwoot/chatwoot",
    "payloadcms/payload", "hoppscotch/hoppscotch", "docmost/docmost", "twentyhq/twenty",
    "langfuse/langfuse", "open-webui/open-webui", "langgenius/dify", "lobehub/lobe-chat",
    "FlowiseAI/Flowise", "maybe-finance/maybe", "documenso/documenso", "formbricks/formbricks",
    "makeplane/plane", "triggerdotdev/trigger", "infisical/infisical", "openobserve/openobserve",
    "appwrite/appwrite", "saleor/saleor-platform", "getsentry/sentry", "mattermost/mattermost",
    "tryghost/Ghost", "strapi/strapi", "nocodb/nocodb", "grafana/grafana", "vercel/next.js",
    "kubernetes/kubernetes",
]
CANDIDATES = [
    ".env.example", ".env.sample", ".env.template", ".env.local.example", ".env.dist",
    "env.example", ".env", "docker/.env.example", "apps/web/.env.example", "api/.env.example",
]


def gh(*args: str) -> str:
    out = subprocess.run(["gh", *args], capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip()[:200])
    return out.stdout


def api(path: str) -> dict | None:
    try:
        return json.loads(gh("api", path))
    except (RuntimeError, json.JSONDecodeError):
        return None


def fetch_file(repo: str, path: str, branch: str) -> str | None:
    url = f"https://raw.githubusercontent.com/{repo}/{branch}/{path}"
    try:
        with urllib.request.urlopen(url, timeout=20) as resp:
            data = resp.read(200_000)
        return data.decode("utf-8", errors="replace")
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError):
        return None


def safe(name: str) -> str:
    return name.replace("/", "__")


def fetch_popular() -> list[dict]:
    CORPUS.mkdir(parents=True, exist_ok=True)
    index: list[dict] = []
    for repo in POPULAR:
        meta = api(f"repos/{repo}")
        if not meta:
            index.append({"repo": repo, "error": "repo"})
            continue
        branch = meta.get("default_branch", "main")
        license_id = (meta.get("license") or {}).get("spdx_id") or ""
        entry = {"repo": repo, "stars": meta.get("stargazers_count"), "license": license_id,
                 "pushed": (meta.get("pushed_at") or "")[:10], "branch": branch, "files": []}
        for path in CANDIDATES:
            text = fetch_file(repo, path, branch)
            if text is None:
                continue
            out = CORPUS / safe(repo) / path.replace("/", "_")
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(text, encoding="utf-8")
            entry["files"].append({"path": path, "saved": str(out.relative_to(WORK)), "bytes": len(text)})
            if path == ".env.example":
                break
        index.append(entry)
        print(f"{repo:<32} files={len(entry['files'])}", file=sys.stderr)
    return index


def fetch_small(limit: int = 18) -> list[dict]:
    """코드 검색에서 작은 저장소를 골라 통째로 받는다 (교차 검증용)."""
    try:
        raw = gh("search", "code", "filename:.env.example", "--limit", "60",
                 "--json", "repository,path")
    except RuntimeError as exc:
        print(f"code search 실패: {exc}", file=sys.stderr)
        return []
    seen = {}
    for item in json.loads(raw):
        r = item["repository"]
        name = r["nameWithOwner"]
        if name in seen or r.get("isFork"):
            continue
        seen[name] = item["path"]
    picks = []
    for name, path in seen.items():
        meta = api(f"repos/{name}")
        if not meta or (meta.get("size") or 10**9) > 8000:
            continue
        picks.append({"repo": name, "path": path, "size_kb": meta.get("size"),
                      "stars": meta.get("stargazers_count"), "license": (meta.get("license") or {}).get("spdx_id"),
                      "branch": meta.get("default_branch", "main"), "pushed": (meta.get("pushed_at") or "")[:10]})
        if len(picks) >= limit:
            break
    REPOS.mkdir(parents=True, exist_ok=True)
    for item in picks:
        dest = REPOS / safe(item["repo"])
        if dest.exists():
            continue
        out = subprocess.run(["git", "clone", "--depth", "1", "--quiet",
                              f"https://github.com/{item['repo']}.git", str(dest)],
                             capture_output=True, text=True)
        item["cloned"] = out.returncode == 0
        if out.returncode != 0:
            item["error"] = out.stderr.strip()[:160]
        print(f"clone {item['repo']:<40} {'ok' if item['cloned'] else 'fail'}", file=sys.stderr)
    return picks


def main() -> int:
    WORK.mkdir(parents=True, exist_ok=True)
    popular = fetch_popular()
    small = fetch_small()
    (CORPUS / "index.json").parent.mkdir(parents=True, exist_ok=True)
    (CORPUS / "index.json").write_text(json.dumps({"popular": popular, "small": small}, ensure_ascii=False, indent=2),
                                       encoding="utf-8")
    ok = [p for p in popular if p.get("files")]
    print(f"인기 저장소 {len(popular)}곳 중 {len(ok)}곳에서 견본을 받았습니다. 작은 저장소 {len(small)}곳.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
