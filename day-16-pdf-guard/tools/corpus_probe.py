#!/usr/bin/env python3
"""공개 PDF 표본을 같은 규칙으로 재서 표로 낸다 — README 의 '실측'은 이 출력에서 가져온다.

    curl 로 받아 둔 폴더를 준다 (기본 tools/.cache):
    python3 tools/corpus_probe.py tools/.cache

    PYTHONPATH=. python3 tools/corpus_probe.py tools/.cache
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

from pdf_guard.inspect import inspect
from pdf_guard.redact import plan
from pdf_guard.rules import BLOCK, INFO, WARN, evaluate


def measure(path: Path, dpi: int = 100) -> dict:
    facts = inspect(path, dpi=dpi, max_pages=200)
    result = evaluate(facts)
    built = plan(facts)
    scanned = [page.number for page in facts.pages if not page.text.strip() and page.images]
    return {
        "file": path.name,
        "pages": facts.page_count,
        "inspected": facts.pages_inspected,
        "mb": round(facts.size_bytes / 1048576, 2),
        "chars": facts.chars,
        "hidden_flat": sum(1 for item in facts.hidden if item.flat),
        "hidden_candidates": len(facts.hidden),
        "block": len(result.by_severity(BLOCK)),
        "warn": len(result.by_severity(WARN)),
        "info": len(result.by_severity(INFO)),
        "score": result.score,
        "verdict": result.verdict,
        "author": bool(facts.metadata.get("author", "").strip()),
        "attachments": len(facts.attachments),
        "scan_pages": len(scanned),
        "redact_places": len(built.items),
        "rules": sorted({finding.rule_id for finding in result.findings}),
        "secrets": sum(hit.count for hit in facts.secrets),
    }


def main(argv: list[str]) -> int:
    folder = Path(argv[1]) if len(argv) > 1 else Path("tools/.cache")
    files = sorted(path for path in folder.glob("*.pdf") if path.is_file())
    if not files:
        print(f"{folder} 에 PDF 가 없습니다", file=sys.stderr)
        return 2
    rows = [measure(path) for path in files]
    print(f"{'file':<22}{'pages':>6}{'MB':>7}{'chars':>9}{'hidden':>8}{'cand':>6}"
          f"{'blk':>5}{'warn':>6}{'inf':>5}{'score':>7}  verdict")
    for row in rows:
        print(f"{row['file']:<22}{row['pages']:>6}{row['mb']:>7.1f}{row['chars']:>9,}"
              f"{row['hidden_flat']:>8}{row['hidden_candidates']:>6}{row['block']:>5}"
              f"{row['warn']:>6}{row['info']:>5}{row['score']:>7}  {row['verdict']}")
    print()
    total = {
        "files": len(rows),
        "pages": sum(row["pages"] for row in rows),
        "chars": sum(row["chars"] for row in rows),
        "hidden_flat": sum(row["hidden_flat"] for row in rows),
        "hidden_candidates": sum(row["hidden_candidates"] for row in rows),
        "block": sum(row["block"] for row in rows),
        "warn": sum(row["warn"] for row in rows),
        "info": sum(row["info"] for row in rows),
        "with_author": sum(1 for row in rows if row["author"]),
        "with_attachments": sum(1 for row in rows if row["attachments"]),
        "scan_pages": sum(row["scan_pages"] for row in rows),
        "redact_places": sum(row["redact_places"] for row in rows),
        "secrets": sum(row["secrets"] for row in rows),
    }
    print(f"합계: 파일 {total['files']}개 · {total['pages']}쪽 · 글자 {total['chars']:,}자"
          f" · 덮인 글자 후보 {total['hidden_candidates']}곳(화면에서 안 보이는 것 {total['hidden_flat']}곳)")
    print(f"      막음 {total['block']} · 주의 {total['warn']} · 참고 {total['info']}"
          f" · 작성자 있는 파일 {total['with_author']}/{total['files']}"
          f" · 첨부 있는 파일 {total['with_attachments']} · 스캔 쪽 {total['scan_pages']}")
    print(f"      지울 자리(기본 계획) {total['redact_places']}곳 · 번호 모양 {total['secrets']}건")
    print()
    rules = Counter()
    for row in rows:
        rules.update(row["rules"])
    print("규칙별 걸린 파일 수: " + ", ".join(f"{rule}×{count}" for rule, count in rules.most_common()))
    out = Path("tools/corpus-stats.json")
    out.write_text(json.dumps({"totals": total, "files": rows}, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"저장: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
