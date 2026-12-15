#!/usr/bin/env python3
"""공개 DOCX 코퍼스를 재서 수치를 남긴다 — `work/corpus-report.json`.

    python3 tools/corpus_probe.py

재는 것
  · 읽힌 문서 / 못 읽은 문서
  · 판정 분포(통과·주의·보류)와 규칙별 적중 수
  · 변경 기록·메모·숨은 글자가 남은 문서 수
  · 문서 속성(작성자·회사·미리보기)이 남은 수
  · 바깥 참조·매크로·고아 그림
  · 문서당 시간
"""

from __future__ import annotations

import json
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
import sys
sys.path.insert(0, str(ROOT))

from docx_guard import bundle, rules  # noqa: E402

CORPUS = ROOT / "work" / "corpus"
OUT = ROOT / "work" / "corpus-report.json"


def main() -> int:
    paths = sorted(path for path in CORPUS.rglob("*")
                   if path.is_file() and path.suffix.lower() in (".docx", ".docm"))
    if not paths:
        raise SystemExit("코퍼스가 없습니다 — tools/fetch_corpus.py 를 먼저 실행하세요")

    audits = []
    started = time.perf_counter()
    for path in paths:
        begin = time.perf_counter()
        audit = bundle.audit_file(path)
        elapsed = time.perf_counter() - begin
        audits.append((audit, elapsed))
    total = time.perf_counter() - started

    verdicts = Counter(audit.verdict for audit, _ in audits)
    rule_hits: Counter = Counter()
    for audit, _ in audits:
        for finding in audit.findings:
            rule_hits[finding.rule] += 1
    area_hits: Counter = Counter()
    for rule, count in rule_hits.items():
        area_hits[rules.RULES[rule].area] += count

    def with_flag(predicate) -> int:
        return sum(1 for audit, _ in audits if predicate(audit))

    unreadable = [audit.name for audit, _ in audits if audit.open_error]
    revisions = with_flag(lambda a: a.stats.get("revisions", {}).get("total", 0) > 0)
    deleted_text = with_flag(lambda a: a.stats.get("revisions", {}).get("deleted_text"))
    comments = with_flag(lambda a: a.stats.get("comments", {}).get("count", 0) > 0)
    unresolved = with_flag(lambda a: a.stats.get("comments", {}).get("unresolved", 0) > 0)
    hidden = with_flag(lambda a: a.stats.get("hidden", {}).get("total", 0) > 0)
    creator = with_flag(lambda a: bool(a.stats.get("metadata", {}).get("core", {}).get("creator")))
    company = with_flag(lambda a: bool(a.stats.get("metadata", {}).get("app", {}).get("Company")))
    thumbnail = with_flag(lambda a: a.stats.get("metadata", {}).get("thumbnail"))
    local_path = with_flag(lambda a: bool(a.stats.get("external", {}).get("local_paths")))
    external = with_flag(lambda a: a.stats.get("external", {}).get("external", 0) > 0)
    macros = with_flag(lambda a: a.stats.get("structure", {}).get("vba"))
    ole = with_flag(lambda a: bool(a.stats.get("structure", {}).get("ole")))
    orphan = with_flag(lambda a: bool(a.stats.get("media", {}).get("orphans")))
    no_alt = with_flag(lambda a: a.stats.get("access", {}).get("images_without_alt", 0) > 0)
    rrn = with_flag(lambda a: a.stats.get("pii", {}).get("rrn", 0) > 0)

    paragraphs = sum(audit.stats.get("text", {}).get("paragraphs", 0) for audit, _ in audits)
    characters = sum(audit.stats.get("text", {}).get("characters", 0) for audit, _ in audits)
    media_bytes = sum(audit.stats.get("media", {}).get("bytes", 0) for audit, _ in audits)
    orphan_bytes = sum(audit.stats.get("media", {}).get("orphan_bytes", 0) for audit, _ in audits)

    payload = {
        "as_of": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "documents": len(audits),
        "unreadable": unreadable,
        "verdicts": dict(verdicts),
        "counts": {
            "block": sum(a.counts()["block"] for a, _ in audits),
            "warn": sum(a.counts()["warn"] for a, _ in audits),
            "info": sum(a.counts()["info"] for a, _ in audits),
        },
        "documents_with": {
            "revisions": revisions,
            "deleted_text": deleted_text,
            "comments": comments,
            "unresolved_comments": unresolved,
            "hidden": hidden,
            "creator": creator,
            "company": company,
            "thumbnail": thumbnail,
            "local_path": local_path,
            "external_refs": external,
            "macros": macros,
            "ole": ole,
            "orphan_media": orphan,
            "images_without_alt": no_alt,
            "rrn": rrn,
        },
        "totals": {
            "paragraphs": paragraphs,
            "characters": characters,
            "media_bytes": media_bytes,
            "orphan_bytes": orphan_bytes,
        },
        "rules": dict(rule_hits.most_common()),
        "areas": dict(area_hits.most_common()),
        "timing": {
            "seconds_total": round(total, 3),
            "ms_per_document": round(total / len(audits) * 1000, 1),
        },
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"문서 {payload['documents']}개 · {total:.2f}초 "
          f"({payload['timing']['ms_per_document']}ms/문서)")
    print(f"판정 {payload['verdicts']} · 막음 {payload['counts']['block']} · "
          f"주의 {payload['counts']['warn']} · 참고 {payload['counts']['info']}")
    print(f"문단 {paragraphs:,} · 글자 {characters:,}")
    print("남은 것 — " + ", ".join(f"{key} {value}" for key, value in
                                  payload["documents_with"].items()))
    print("많이 걸린 규칙 — " + ", ".join(f"{rule} {count}" for rule, count
                                        in rule_hits.most_common(8)))
    print(f"→ {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
