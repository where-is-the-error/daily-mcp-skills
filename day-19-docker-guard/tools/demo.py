#!/usr/bin/env python3
"""전/후 데모 — 같은 폴더를 고치기 전과 후로 재서 비교한다.

    python3 tools/demo.py

예제 폴더(examples/context)를 임시 폴더로 복사한 뒤:
  1) Dockerfile.before + 컨텍스트  → 점수·판정·걸린 규칙
  2) fix --out + .dockerignore 후보 → 다시 재서 비교
"""

from __future__ import annotations

import argparse
import json
import shutil
import tempfile
from pathlib import Path

from docker_guard import fix as fixmod
from docker_guard import ignore as ignoremod
from docker_guard import report as reportmod
from docker_guard.audit import audit_dockerfile, compare
from docker_guard.dockerfile import parse_file

ROOT = Path(__file__).resolve().parent.parent


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", default="")
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "app"
        shutil.copytree(ROOT / "examples" / "context", work)
        before_df = parse_file(work / "Dockerfile")
        before_ctx = ignoremod.scan_context(work, dockerfile="Dockerfile")
        before = audit_dockerfile(before_df, before_ctx)
        print("── 전 ─────────────────────────────────────────────")
        print(reportmod.render_audit(before, severity="warn"))
        print(f"컨텍스트: 파일 {sum(1 for e in before_ctx.sent if not e.is_dir)}개 · "
              f"{before_ctx.sent_bytes}바이트")
        print()

        fixed = Path(tmp) / "Dockerfile.fixed"      # 컨텍스트 밖에 쓴다 (산출물이 섞이지 않게)
        fixmod.apply_file(work / "Dockerfile", fixed, context=before_ctx)
        shutil.copy(ROOT / "examples" / "Dockerfile.context", work / "Dockerfile")
        patterns = ignoremod.suggest_patterns(ignoremod.scan_context(work, dockerfile="Dockerfile"))
        (work / ".dockerignore").write_text("\n".join(patterns) + "\n", encoding="utf-8")
        after_df = parse_file(work / "Dockerfile")
        after_ctx = ignoremod.scan_context(work, dockerfile="Dockerfile")
        after = audit_dockerfile(after_df, after_ctx)
        print("── 후 ─────────────────────────────────────────────")
        print(reportmod.render_audit(after, severity="info"))
        print(f"컨텍스트: 파일 {sum(1 for e in after_ctx.sent if not e.is_dir)}개 · "
              f"{after_ctx.sent_bytes}바이트 · 비밀 이름 파일 {len(ignoremod.secret_entries(after_ctx))}개")
        print(f".dockerignore {len(patterns)}줄: " + " · ".join(patterns))
        print()
        print("── 비교 ───────────────────────────────────────────")
        print(reportmod.render_compare(compare(before, after)))
        if args.json:
            Path(args.json).write_text(json.dumps({
                "before": {"score": before.score(), "verdict": before.verdict(),
                           "blocks": len(before.blocks), "findings": len(before.findings),
                           "context_files": sum(1 for e in before_ctx.sent if not e.is_dir),
                           "context_bytes": before_ctx.sent_bytes},
                "after": {"score": after.score(), "verdict": after.verdict(),
                          "blocks": len(after.blocks), "findings": len(after.findings),
                          "context_files": sum(1 for e in after_ctx.sent if not e.is_dir),
                          "context_bytes": after_ctx.sent_bytes},
                "ignore_patterns": patterns,
            }, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
