#!/usr/bin/env python3
"""다른 구현과 맞대 본다 — python-docx 를 정답지로.

    python3 tools/crosscheck.py

우리가 XML 을 직접 읽어 뽑은 값과, python-docx 가 객체 모델로 돌려주는 값을 같은 조건에서
비교한다. 조건을 맞추려고 **본문 바로 아래 문단**(`w:body` 의 직계 `w:p`)만 쓴다 —
python-docx 의 `document.paragraphs` 도 표·텍스트 상자 안의 문단은 돌려주지 않는다.

비교 항목
  1. 본문 문단 글자 (공백 정규화 후 완전 일치)
  2. 본문 표 개수 · 표 안 첫 칸 글자
  3. core 속성 4개 (author · title · revision · last_modified_by)
  4. 그림 개수 (wp:docPr)
  5. 전체 글자 추출 (우리 쪽) 이 python-docx 본문 글자를 **포함**하는가
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from docx_guard import ooxml  # noqa: E402
from docx_guard.package import load  # noqa: E402

CORPUS = ROOT / "work" / "corpus"
EXAMPLES = ROOT / "examples"
OUT = ROOT / "work" / "crosscheck-report.json"
WP = "{" + ooxml.NS["wp"] + "}"


def squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def our_paragraphs(package) -> list[str]:
    root = package.xml(package.main_part)
    body = root.find(ooxml.w("body"))
    if body is None:
        return []
    return [squash(ooxml.paragraph_text(node)) for node in body
            if node.tag == ooxml.w("p")]


def our_tables(package) -> list[str]:
    root = package.xml(package.main_part)
    body = root.find(ooxml.w("body"))
    if body is None:
        return []
    out: list[str] = []
    for table in body:
        if table.tag != ooxml.w("tbl"):
            continue
        first = ""
        for row in ooxml.rows(table):
            for cell in ooxml.cells(row):
                first = squash(ooxml.paragraph_text(cell))
                break
            break
        out.append(first)
    return out


def our_drawings(package) -> int:
    root = package.xml(package.main_part)
    return sum(1 for node in ooxml.walk(root) if node.tag == WP + "docPr")


PYDOCX_DEFAULTS = {
    "author": {"python-docx"},
    "last_modified_by": {"python-docx"},
    "title": {"Word Document"},
    "revision": {"1", ""},
}


def adjusted(ours: str, theirs: str, key: str) -> bool:
    """python-docx 는 core.xml 이 비면 자기 기본값을 채운다 — 그건 문서 내용이 아니다."""
    if ours == theirs:
        return True
    return not ours and theirs in PYDOCX_DEFAULTS.get(key, set())


def subsequence(needles: list[str], haystack: list[str]) -> bool:
    """python-docx 가 본 문단이 우리 결과 안에 **순서대로** 있는가 (우리가 더 보는 것은 허용)."""
    index = 0
    for text in haystack:
        if index < len(needles) and text == needles[index]:
            index += 1
    return index == len(needles)


def compare(path: Path) -> dict:
    import docx

    package = load(path)
    document = docx.Document(str(path))

    ours = [text for text in our_paragraphs(package) if text]
    theirs = [squash(paragraph.text) for paragraph in document.paragraphs]
    theirs = [text for text in theirs if text]

    tables_ours = our_tables(package)
    tables_theirs = []
    for table in document.tables:
        first = ""
        for row in table.rows:
            for cell in row.cells:
                first = squash(cell.text)
                break
            break
        tables_theirs.append(first)

    props_ours = {
        "author": (package.has("docProps/core.xml") and
                   (our_core(package).get("creator") or "")) or "",
        "title": (our_core(package).get("title") or ""),
        "revision": (our_core(package).get("revision") or ""),
        "last_modified_by": (our_core(package).get("lastModifiedBy") or ""),
    }
    props_theirs = {
        "author": document.core_properties.author or "",
        "title": document.core_properties.title or "",
        "revision": str(document.core_properties.revision or ""),
        "last_modified_by": document.core_properties.last_modified_by or "",
    }
    drawings_ours = our_drawings(package)
    drawings_theirs = len(document.inline_shapes)

    whole = squash(ooxml.visible_text(package))
    contains = all(text in whole for text in theirs) if theirs else True

    return {
        "name": path.name,
        "paragraphs_ours": len(ours),
        "paragraphs_theirs": len(theirs),
        "paragraphs_equal": ours == theirs,
        "paragraph_diff": _diff(ours, theirs) if ours != theirs else [],
        "tables_ours": len(tables_ours),
        "tables_theirs": len(tables_theirs),
        "tables_equal": tables_ours == tables_theirs,
        "props_equal": props_ours == props_theirs,
        "props_equal_adjusted": all(adjusted(props_ours[key], props_theirs[key], key)
                                    for key in props_ours),
        "props_diff": {key: [props_ours[key], props_theirs[key]]
                       for key in props_ours if props_ours[key] != props_theirs[key]},
        "paragraphs_superset": subsequence(theirs, ours),
        "extra_paragraphs": max(0, len(ours) - len(theirs)),
        "drawings_ours": drawings_ours,
        "drawings_theirs": drawings_theirs,
        "contains": contains,
    }


def our_core(package) -> dict[str, str]:
    from docx_guard import metadata
    return metadata.read_core(package)


def _diff(ours: list[str], theirs: list[str], limit: int = 2) -> list[dict]:
    out: list[dict] = []
    for index in range(min(len(ours), len(theirs))):
        if ours[index] != theirs[index]:
            out.append({"index": index, "ours": ours[index][:60], "theirs": theirs[index][:60]})
            if len(out) >= limit:
                break
    if not out and len(ours) != len(theirs):
        out.append({"index": min(len(ours), len(theirs)),
                    "ours": (ours + [""])[-1][:40], "theirs": (theirs + [""])[-1][:40]})
    return out


def main() -> int:
    paths = sorted(path for path in list(CORPUS.rglob("*.docx")) + list(EXAMPLES.rglob("*.docx"))
                   if path.is_file())
    if not paths:
        raise SystemExit("코퍼스가 없습니다 — tools/fetch_corpus.py 를 먼저 실행하세요")

    rows = []
    for path in paths:
        try:
            rows.append(compare(path))
        except Exception as exc:                    # 읽지 못한 문서는 따로 센다
            rows.append({"name": path.name, "error": f"{type(exc).__name__}: {exc}"})

    ok = [row for row in rows if "error" not in row]
    summary = {
        "as_of": __import__("time").strftime("%Y-%m-%dT%H:%M:%SZ", __import__("time").gmtime()),
        "documents": len(rows),
        "compared": len(ok),
        "errors": [row for row in rows if "error" in row],
        "paragraphs_equal": sum(1 for row in ok if row["paragraphs_equal"]),
        "paragraphs": sum(row["paragraphs_theirs"] for row in ok),
        "tables_equal": sum(1 for row in ok if row["tables_equal"]),
        "tables": sum(row["tables_theirs"] for row in ok),
        "props_equal": sum(1 for row in ok if row["props_equal"]),
        "props_equal_adjusted": sum(1 for row in ok if row["props_equal_adjusted"]),
        "props_fields": len(ok) * 4,
        "paragraphs_superset": sum(1 for row in ok if row["paragraphs_superset"]),
        "extra_paragraphs": sum(row["extra_paragraphs"] for row in ok),
        "drawings_equal": sum(1 for row in ok if row["drawings_ours"] == row["drawings_theirs"]),
        "drawings": sum(row["drawings_theirs"] for row in ok),
        "contains": sum(1 for row in ok if row["contains"]),
        "mismatch": [row for row in ok if not (row["paragraphs_equal"] and row["tables_equal"]
                                               and row["props_equal"])][:10],
    }
    OUT.write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"비교 {summary['compared']}/{summary['documents']}개 "
          f"(읽지 못함 {len(summary['errors'])})")
    print(f"문단 {summary['paragraphs_equal']}/{summary['compared']} 일치 "
          f"(문단 {summary['paragraphs']:,}개)")
    print(f"표 {summary['tables_equal']}/{summary['compared']} 일치 (표 {summary['tables']}개)")
    print(f"속성 {summary['props_equal']}/{summary['compared']} 일치 "
          f"(python-docx 기본값 보정 후 {summary['props_equal_adjusted']}/"
          f"{summary['compared']}, 필드 {summary['props_fields']}개)")
    print(f"python-docx 가 본 문단을 모두 담은 문서 {summary['paragraphs_superset']}/"
          f"{summary['compared']} (우리가 더 본 문단 {summary['extra_paragraphs']}개)")
    print(f"그림 {summary['drawings_equal']}/{summary['compared']} 일치 "
          f"(그림 {summary['drawings']}개)")
    print(f"포함 관계 {summary['contains']}/{summary['compared']}")
    for row in summary["mismatch"]:
        print(f"  불일치 {row['name']}: {row['paragraph_diff'] or row['props_diff']}")
    print(f"→ {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
