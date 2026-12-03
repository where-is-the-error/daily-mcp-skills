#!/usr/bin/env python3
"""공개 저장소의 워크플로 파일을 받아 온다 (실측용 코퍼스).

    python3 tools/fetch_corpus.py --out /tmp/corpus --limit 4
    python3 tools/fetch_corpus.py --repos actions/checkout,kubernetes/kubernetes

`gh api` 로 .github/workflows 목록을 받고 raw 주소로 내려받는다. 토큰은 gh 가 들고 있다.
받은 파일마다 어디서 왔는지 manifest.json 에 적는다 — 나중에 숫자를 말할 때 출처가 필요하다.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import urllib.request
from pathlib import Path

DEFAULT_REPOS = [
    "actions/checkout",
    "actions/setup-node",
    "actions/cache",
    "actions/upload-artifact",
    "docker/build-push-action",
    "astral-sh/ruff",
    "vitejs/vite",
    "pnpm/pnpm",
    "denoland/deno",
    "nodejs/node",
    "python/cpython",
    "rust-lang/rust",
    "kubernetes/kubernetes",
    "microsoft/vscode",
    "home-assistant/core",
    "grafana/grafana",
    "prometheus/prometheus",
    "facebook/react",
    "vercel/next.js",
    "tauri-apps/tauri",
]


def gh_json(args: list[str]):
    result = subprocess.run(["gh", *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip()[:200])
    return json.loads(result.stdout)


def list_workflows(repo: str) -> list[dict]:
    try:
        items = gh_json(["api", f"repos/{repo}/contents/.github/workflows"])
    except (RuntimeError, json.JSONDecodeError):
        return []
    if not isinstance(items, list):
        return []
    return [item for item in items
            if item.get("type") == "file" and item.get("name", "").endswith((".yml", ".yaml"))]


def download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "ci-guard-corpus"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="corpus")
    parser.add_argument("--repos", default="")
    parser.add_argument("--limit", type=int, default=6, help="저장소마다 받을 파일 수 (0=전부)")
    args = parser.parse_args(argv)

    repos = [r.strip() for r in args.repos.split(",") if r.strip()] or DEFAULT_REPOS
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    manifest: list[dict] = []

    for repo in repos:
        files = list_workflows(repo)
        if args.limit:
            files = files[: args.limit]
        got = 0
        for item in files:
            name = item["name"]
            target = out / f"{repo.replace('/', '__')}__{name}"
            if target.exists():
                got += 1
                continue
            try:
                data = download(item["download_url"])
            except Exception as exc:  # pragma: no cover - 네트워크
                print(f"  ! {repo}/{name}: {exc}", file=sys.stderr)
                continue
            target.write_bytes(data)
            manifest.append({"repo": repo, "path": item["path"], "file": target.name,
                             "url": item["html_url"], "bytes": len(data)})
            got += 1
        print(f"{repo}: {got}개")

    manifest_path = out / "manifest.json"
    existing = []
    if manifest_path.exists():
        try:
            existing = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            existing = []
    merged = {entry["url"]: entry for entry in existing}
    for entry in manifest:
        merged[entry["url"]] = entry
    manifest_path.write_text(json.dumps(sorted(merged.values(), key=lambda e: e["url"]),
                                        ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"총 {len(merged)}개 · {manifest_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
