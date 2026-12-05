#!/usr/bin/env python3
"""실제 저장소 폴더를 빌드 컨텍스트로 보고 잰다 — 저장소에는 파일을 넣지 않는다.

    python3 tools/context_probe.py --repo /workspace/.tmp-day19/awesome-compose

Dockerfile 이 있는 폴더마다 `docker build <그 폴더>` 를 했다고 치고,
무엇이 몇 바이트로 나가는지, 후보 .dockerignore 를 쓰면 얼마나 줄고 비밀이 몇 개 사라지는지 센다.
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

from docker_guard import ignore as ignoremod


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default="/workspace/.tmp-day19/awesome-compose")
    parser.add_argument("--json", default="")
    args = parser.parse_args(argv)
    root = Path(args.repo)
    if not root.exists():
        raise SystemExit(f"{root} 가 없습니다 — 먼저 git clone 하세요")
    contexts = [p.parent for p in sorted(root.rglob("Dockerfile"))]
    contexts.append(root)                       # 저장소 루트에서 빌드하는 경우도 흔하다
    rows = []
    for folder in contexts:
        ctx = ignoremod.scan_context(folder)
        secrets = ignoremod.secret_entries(ctx)
        patterns = ignoremod.suggest_patterns(ctx)
        after = ignoremod.measure_with(ctx, patterns)
        rows.append({
            "folder": str(folder.relative_to(root)) or ".",
            "ignore": bool(ctx.ignore_file),
            "files": sum(1 for e in ctx.sent if not e.is_dir),
            "bytes": ctx.sent_bytes,
            "secrets": len(secrets),
            "secret_files": [entry.path for entry, _ in secrets][:4],
            "suggested": patterns,
            "bytes_after": after["bytes_after"],
            "files_after": after["files_after"],
            "secrets_after": after["secrets_left"],
        })
    total_bytes = sum(row["bytes"] for row in rows)
    after_bytes = sum(row["bytes_after"] for row in rows)
    with_secrets = [row for row in rows if row["secrets"]]
    print(f"컨텍스트 {len(rows)}개 · 보내지는 파일 {sum(r['files'] for r in rows):,}개 · "
          f"{total_bytes / 1048576:.1f}MB")
    print(f"평균 {statistics.mean(r['bytes'] for r in rows) / 1024:.0f}KB · "
          f"중앙값 {statistics.median(r['bytes'] for r in rows) / 1024:.0f}KB")
    print(f".dockerignore 있는 컨텍스트 {sum(1 for r in rows if r['ignore'])}개")
    print()
    print(f"비밀 이름 파일이 보내지는 컨텍스트 {len(with_secrets)}개 / {len(rows)}개")
    for row in with_secrets[:10]:
        print(f"  {row['folder']:<40} {row['secrets']}개  {row['secret_files']}")
    print()
    print(f"후보 .dockerignore 를 쓰면 {total_bytes / 1048576:.1f}MB → {after_bytes / 1048576:.1f}MB "
          f"({(1 - after_bytes / max(1, total_bytes)) * 100:.1f}% 줄음) · "
          f"파일 {sum(r['files'] for r in rows):,} → {sum(r['files_after'] for r in rows):,}")
    print(f"남는 비밀 이름 파일 {sum(r['secrets_after'] for r in rows)}개")
    print()
    print("가장 큰 컨텍스트 5")
    for row in sorted(rows, key=lambda r: -r["bytes"])[:5]:
        print(f"  {row['bytes'] / 1048576:>7.1f}MB  파일 {row['files']:>6,}  {row['folder']}")
    print()
    print("후보 패턴 (전체에서 가장 자주 제안된 것)")
    from collections import Counter
    counter = Counter(pattern for row in rows for pattern in row["suggested"])
    for pattern, count in counter.most_common(12):
        print(f"  {count:>3}개 컨텍스트  {pattern}")
    if args.json:
        Path(args.json).write_text(json.dumps({
            "contexts": len(rows), "files": sum(r["files"] for r in rows),
            "bytes": total_bytes, "bytes_after": after_bytes,
            "with_secrets": len(with_secrets),
            "secrets_total": sum(r["secrets"] for r in rows),
            "rows": rows,
        }, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
