#!/usr/bin/env python3
"""예제 매니페스트가 가리키는 패키지의 스냅샷을 만든다 (네트워크 사용).

    python tools/snapshot.py                # examples 의 모든 매니페스트
    python tools/snapshot.py --limit 40     # 패키지당 보관할 최근 버전 수

세 단계.
1) 레지스트리에서 **모든** 버전 목록을 받는다 (메모리에서만).
2) 매니페스트의 범위를 실제 버전으로 푼다 — 그 버전이 진짜 검사 대상이다.
3) 대상 버전 + 최신 + 최근 몇 개만 OSV·deps.dev 에 물어 조언·라이선스를 붙이고,
   저장할 때 최근 limit 개(+대상)로 줄인다.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dep_guard import fetch, manifest as manifest_module, resolve  # noqa: E402
from dep_guard.models import canonical_name  # noqa: E402
from dep_guard.store import Store  # noqa: E402

MANIFESTS = [
    ROOT / "examples" / "portfolio-app" / "package.json",
    ROOT / "examples" / "neutral-app" / "package.json",
    ROOT / "examples" / "py-service" / "requirements.txt",
    ROOT / "examples" / "py-service" / "legacy-requirements.txt",
]
OSV_RECENT = 5


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--data", default="")
    args = parser.parse_args(argv)
    store = Store(args.data or None)

    requirements: dict[tuple[str, str], list] = {}
    for path in MANIFESTS:
        document = manifest_module.detect(path)
        for dep in document.deps:
            key = (dep.ecosystem, canonical_name(dep.name, dep.ecosystem))
            requirements.setdefault(key, []).append(resolve.requirement_for(dep))

    print(f"패키지 {len(requirements)}개")
    for index, ((ecosystem, name), reqs) in enumerate(sorted(requirements.items()), start=1):
        try:
            meta = (fetch.fetch_npm(name, limit=0) if ecosystem == "npm"
                    else fetch.fetch_pypi(name, limit=0))
            targets: list[str] = []
            for requirement in reqs:
                version = resolve.resolve_version(meta, requirement)
                if version and version not in targets:
                    targets.append(version)
            recent = [item.version for item in meta.versions[-OSV_RECENT:]]
            wanted = [meta.latest] + targets + recent
            wanted = [item for item in wanted if item and meta.version(item)]
            meta = fetch.enrich(meta, wanted)
            fetch.trim(meta, args.limit, targets)
            store.save(meta)
            checked = sum(1 for item in meta.versions if item.advisory_checked)
            advisories = sum(len(item.advisories) for item in meta.versions)
            print(f"  {index:2}/{len(requirements)} {ecosystem}:{name:<20} 버전 {len(meta.versions):>3} "
                  f"· 대상 {targets or ['-']} · 조언 {advisories:>2} · 조회 {checked} · 최신 {meta.latest}")
        except Exception as exc:  # noqa: BLE001
            print(f"  {index:2}/{len(requirements)} ! {ecosystem}:{name} — {exc}")
    print(f"저장: {store.root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
