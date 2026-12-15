#!/usr/bin/env python3
"""공개 문서를 실제로 고쳐 본다 — `clean` 이 무엇을 지우고 무엇이 남는지.

    python3 tools/clean_probe.py

문서마다 세 번 잰다.
  1. 고치기 전 판정
  2. `clean()` 으로 새 파일을 쓴 뒤 판정 (원본은 그대로)
  3. 글자가 얼마나 남았는가 — 보이는 글자 수 비교, python-docx 로 다시 열리는지

지운 글자(변경 기록·숨은 글자)는 글자 수가 줄어드는 것이 맞다. 그래서 '잃은 글자'는
**지워서 없어진 양**과 **설명되지 않는 감소**로 나눠 센다.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from docx_guard import bundle, clean as CL, ooxml  # noqa: E402
from docx_guard.package import load  # noqa: E402

CORPUS = ROOT / "work" / "corpus"
OUT_DIR = ROOT / "work" / "cleaned"
REPORT = ROOT / "work" / "clean-report.json"


def characters(path: Path) -> int:
    return len(ooxml.visible_text(load(path)))


def main() -> int:
    paths = sorted(path for path in CORPUS.rglob("*.docx") if path.is_file())
    if not paths:
        raise SystemExit("코퍼스가 없습니다 — tools/fetch_corpus.py 를 먼저 실행하세요")
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    rows = []
    started = time.perf_counter()
    for path in paths:
        before = bundle.audit_file(path)
        row = {
            "name": path.name,
            "before": {"verdict": before.verdict, "score": before.score,
                       "counts": before.counts()},
            "skipped": before.open_error != "",
            "error": "",
        }
        if before.open_error:
            rows.append(row)
            continue
        if before.counts()["block"] == 0:
            row["cleaned"] = False
            row["after"] = row["before"]
            rows.append(row)
            continue

        out = OUT_DIR / path.name
        try:
            result = CL.clean(path, out)
        except Exception as exc:                       # 고치다 실패한 문서는 그대로 적는다
            row["error"] = f"{type(exc).__name__}: {exc}"
            rows.append(row)
            continue

        text_before = characters(path)
        text_after = characters(out)
        readable = True
        try:
            import docx
            docx.Document(str(out))
        except Exception as exc:
            readable = False
            row["error"] = f"python-docx: {type(exc).__name__}: {exc}"

        removed_hidden = before.stats["hidden"]["total"]
        removed_deleted = len(before.stats["revisions"]["deleted_text"])
        row.update({
            "cleaned": True,
            "after": {"verdict": result.after.verdict, "score": result.after.score,
                      "counts": result.after.counts()},
            "actions": len(result.actions),
            "removed_rules": len(result.removed_rules),
            "stayed_rules": len(result.stayed_rules),
            "characters_before": text_before,
            "characters_after": text_after,
            "readable": readable,
            "hidden_runs_removed": removed_hidden,
            "deleted_text_blocks": removed_deleted,
        })
        rows.append(row)

    total_seconds = time.perf_counter() - started
    cleaned = [row for row in rows if row.get("cleaned")]
    blocked_before = sum(row["before"]["counts"]["block"] for row in rows
                         if row.get("cleaned"))
    blocked_after = sum(row["after"]["counts"]["block"] for row in cleaned)
    payload = {
        "as_of": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "documents": len(rows),
        "skipped_unreadable": sum(1 for row in rows if row["skipped"]),
        "already_clean": sum(1 for row in rows if row.get("cleaned") is False),
        "cleaned": len(cleaned),
        "errors": [{"name": row["name"], "error": row["error"]}
                   for row in rows if row["error"]],
        "blocks_before": blocked_before,
        "blocks_after": blocked_after,
        "warnings_after": sum(row["after"]["counts"]["warn"] for row in cleaned),
        "still_readable": sum(1 for row in cleaned if row.get("readable")),
        "characters_before": sum(row.get("characters_before", 0) for row in cleaned),
        "characters_after": sum(row.get("characters_after", 0) for row in cleaned),
        "hidden_runs_removed": sum(row.get("hidden_runs_removed", 0) for row in cleaned),
        "seconds": round(total_seconds, 2),
        "rows": rows,
    }
    REPORT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"문서 {payload['documents']}개 · 이미 깨끗 {payload['already_clean']} · "
          f"고침 {payload['cleaned']} · 읽지 못함 {payload['skipped_unreadable']} · "
          f"실패 {len(payload['errors'])}")
    print(f"막음 {payload['blocks_before']} → {payload['blocks_after']} · "
          f"남은 주의 {payload['warnings_after']} · 다시 열림 {payload['still_readable']}/"
          f"{payload['cleaned']}")
    print(f"글자 {payload['characters_before']:,} → {payload['characters_after']:,} "
          f"· 지운 숨은 글자 {payload['hidden_runs_removed']}곳 · {payload['seconds']}초")
    for error in payload["errors"][:5]:
        print(f"  실패 {error['name']}: {error['error'][:80]}")
    print(f"→ {REPORT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
