#!/usr/bin/env python3
"""공개 저장소에서 cron 이 적힌 파일만 모아 온다 (저장소에는 데이터를 넣지 않는다).

    python3 tools/fetch_corpus.py --out /workspace/.tmp-day20/corpus

- GitHub Actions 워크플로: `git clone --depth 1 --filter=blob:none --sparse` 로 `.github` 만 받는다.
- 시스템 crontab: `gh search code filename:crontab` 로 찾은 파일을 raw 로 받는다.

결과 폴더에는 `manifest.json` (출처) 과 `workflows/<owner>__<repo>/<path>`,
`crontabs/<owner>__<repo>__<이름>` 이 남는다.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

WORKFLOW_REPOS = [
    "nodejs/node",
    "nextcloud/server",
    "home-assistant/core",
    "hacs/integration",
    "pi-hole/pi-hole",
    "actions/starter-workflows",
    "microsoft/vscode",
    "kubernetes/kubernetes",
    "grafana/grafana",
    "n8n-io/n8n",
    "immich-app/immich",
    "ollama/ollama",
    "rust-lang/rust",
    "python/cpython",
    "vercel/next.js",
    "denoland/deno",
    "go-gitea/gitea",
    "jellyfin/jellyfin",
    "paperless-ngx/paperless-ngx",
    "tailscale/tailscale",
    "syncthing/syncthing",
    "hashicorp/terraform",
    "apache/airflow",
    "django/django",
]


def run(cmd: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=str(cwd) if cwd else None, capture_output=True, text=True)


def clone_workflows(repo: str, work: Path, out: Path, manifest: list[dict]) -> None:
    folder = work / repo.replace("/", "__")
    if folder.exists() and not (folder / ".git").exists():
        folder = work / (repo.replace("/", "__") + "-b")
    if not folder.exists():
        result = run(["git", "clone", "-q", "--depth", "1", "--filter=blob:none", "--sparse",
                      f"https://github.com/{repo}.git", str(folder)])
        if result.returncode != 0:
            print(f"  ! {repo}: {result.stderr.strip().splitlines()[-1] if result.stderr else 'clone 실패'}")
            return
    run(["git", "sparse-checkout", "set", ".github"], folder)
    files = sorted((folder / ".github").rglob("*.y*ml")) if (folder / ".github").exists() else []
    kept = 0
    for path in files:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "cron:" not in text and "schedule:" not in text:
            continue
        target = out / "workflows" / repo.replace("/", "__") / path.relative_to(folder)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        manifest.append({"kind": "workflow", "repo": repo, "path": str(path.relative_to(folder)),
                         "url": f"https://github.com/{repo}/blob/HEAD/{path.relative_to(folder)}"})
        kept += 1
    print(f"  · {repo}: 워크플로 {len(files)}개 중 schedule/cron {kept}개")
    # 클론은 남겨 둔다 — 지우려 하면 다른 프로세스가 잡고 있을 수 있다(이어받기 가능).


def fetch_crontabs(work: Path, out: Path, manifest: list[dict], limit: int) -> None:
    query = "filename:crontab"
    result = run(["gh", "search", "code", query, "--limit", str(limit),
                  "--json", "repository,path"])
    if result.returncode != 0:
        print(f"  ! crontab 검색 실패: {result.stderr.strip()[:120]}")
        return
    items = json.loads(result.stdout or "[]")
    seen: set[tuple[str, str]] = set()
    for item in items:
        repo = item["repository"]["nameWithOwner"]
        path = item["path"]
        if (repo, path) in seen or not path.endswith(("crontab", "crontab.txt", ".cron", "crontab.txt")):
            continue
        seen.add((repo, path))
        raw = f"https://raw.githubusercontent.com/{repo}/HEAD/{path}"
        got = run(["curl", "-fsSL", raw])
        if got.returncode != 0 or not got.stdout.strip():
            continue
        name = f"{repo.replace('/', '__')}__{path.replace('/', '_')}"
        target = out / "crontabs" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(got.stdout, encoding="utf-8")
        manifest.append({"kind": "crontab", "repo": repo, "path": path, "url": raw})
        print(f"  · crontab {repo}/{path}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="/workspace/.tmp-day20/corpus")
    parser.add_argument("--work", default="/workspace/.tmp-day20/clones")
    parser.add_argument("--crontab-limit", type=int, default=30)
    parser.add_argument("--skip-crontabs", action="store_true")
    parser.add_argument("--repos", nargs="*", default=None, help="이 저장소들만 (이어받기용)")
    parser.add_argument("--skip-workflows", action="store_true")
    parser.add_argument("--append", action="store_true", help="기존 manifest 에 덧붙인다")
    args = parser.parse_args(argv)

    out = Path(args.out)
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    (out / "workflows").mkdir(parents=True, exist_ok=True)
    manifest: list[dict] = []

    manifest_path = out / "manifest.json"
    if args.append and manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for repo in ([] if args.skip_workflows else (args.repos or WORKFLOW_REPOS)):
        clone_workflows(repo, work, out, manifest)
    if not args.skip_crontabs:
        fetch_crontabs(work, out, manifest, args.crontab_limit)

    seen: set[tuple[str, str, str]] = set()
    unique = []
    for item in manifest:
        key = (item["kind"], item["repo"], item["path"])
        if key not in seen:
            seen.add(key)
            unique.append(item)
    manifest = unique
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1),
                             encoding="utf-8")
    kinds: dict[str, int] = {}
    for item in manifest:
        kinds[item["kind"]] = kinds.get(item["kind"], 0) + 1
    print(f"\n{out} — {kinds}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
