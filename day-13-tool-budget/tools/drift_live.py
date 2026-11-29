#!/usr/bin/env python3
"""실제 응답 대조 — 살아 있는 공개 API 두 곳의 응답을 스펙과 맞댄다.

    python3 tools/drift_live.py

1) Petstore v3 (https://petstore3.swagger.io) — 실제 공개 테스트 서버
2) GitHub REST (api.github.com) — gh CLI 로 받은 실제 저장소·이슈 응답

네트워크가 없으면 이미 받아 둔 tools/.cache/ 의 응답을 쓴다.
결과는 tools/drift-result.json 에 남긴다. 어느 쪽도 응답을 조작하지 않는다.
"""

from __future__ import annotations

import json
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tool_budget import drift, spec  # noqa: E402

CACHE = ROOT / "tools" / ".cache"


def fetch_json(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "tool-budget-drift/0.1"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read().decode("utf-8")


def gh_json(path: str) -> str:
    result = subprocess.run(["gh", "api", path], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip()[:200])
    return result.stdout


def cache(name: str, producer) -> str:
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / name
    if path.exists() and path.stat().st_size > 0:
        return path.read_text(encoding="utf-8")
    text = producer()
    path.write_text(text, encoding="utf-8")
    return text


def main() -> int:
    rows = []

    pet_spec_path = CACHE / "openapi.json"
    if not pet_spec_path.exists():
        print("먼저 tools/corpus_probe.py 를 실행하세요 (스펙 캐시 필요).")
        return 1
    pet = spec.load(pet_spec_path.read_text(encoding="utf-8"), source="petstore-v3")
    payload = cache("live-pet-findbystatus.json",
                    lambda: fetch_json("https://petstore3.swagger.io/api/v3/pet/findByStatus?status=available"))
    result = drift.against(pet, "GET /pet/findByStatus", payload)
    rows.append({"api": "petstore-v3", "operation": result.operation, "status": result.status,
                 "nodes": result.nodes, "findings": [f.__dict__ for f in result.findings]})
    print(f"  petstore 조회 응답 노드 {result.nodes:,} · 어긋난 자리 {len(result.findings)}")

    gh_spec_path = CACHE / "api.github.com.json"
    if not gh_spec_path.exists():
        gh_spec_path = CACHE / "github-rest.json"
    if gh_spec_path.exists():
        gh = spec.load(gh_spec_path.read_text(encoding="utf-8"), source="github-rest")
        for name, path, operation in (
            ("live-gh-repo.json", "/repos/cli/cli", "repos/get"),
            ("live-gh-issues.json", "/repos/cli/cli/issues?per_page=2", "issues/list-for-repo"),
        ):
            payload = cache(name, lambda path=path: gh_json(path))
            res = drift.against(gh, operation, payload)
            rows.append({"api": "github-rest", "operation": res.operation, "status": res.status,
                         "nodes": res.nodes, "findings": [f.__dict__ for f in res.findings]})
            print(f"  github {operation} 응답 노드 {res.nodes:,} · 어긋난 자리 {len(res.findings)}")

    out = ROOT / "tools" / "drift-result.json"
    out.write_text(json.dumps({"measured": __import__("time").strftime("%Y-%m-%d %H:%M:%S"), "rows": rows},
                              ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"→ {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
