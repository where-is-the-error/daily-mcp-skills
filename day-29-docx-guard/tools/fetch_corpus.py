#!/usr/bin/env python3
"""공개 DOCX 코퍼스를 내려받는다 — **저장소에 넣지 않는다**(work/ 는 gitignore).

    python3 tools/fetch_corpus.py            # 없으면 받는다
    python3 tools/fetch_corpus.py --force    # 다시 받는다

출처
  · Apache Tika 시험 문서 65개 (Apache-2.0) — 메모·첨부·외부 참조·서식 파일이 섞여 있다
  · python-docx 시험 문서 4개 (MIT)

파일은 `work/corpus/` 에만 두고, 분석 결과(수치)만 저장소에 남긴다.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "work"
CORPUS = WORK / "corpus"

TIKA_REPO = "apache/tika"
TIKA_PATH = ("tika-parsers/tika-parsers-standard/tika-parsers-standard-modules/"
             "tika-parser-microsoft-module/src/test/resources/test-documents")
DOCX_REPO = "python-openxml/python-docx"
DOCX_PATH = "tests/test_files"

TIKA_LICENSE = "Apache-2.0"
DOCX_LICENSE = "MIT"


def gh_json(endpoint: str):
    result = subprocess.run(["gh", "api", endpoint], capture_output=True)
    if result.returncode != 0:
        raise SystemExit(f"gh api 실패: {endpoint}\n{result.stderr.decode()[:300]}")
    return json.loads(result.stdout.decode())


def gh_raw(endpoint: str) -> bytes:
    result = subprocess.run(
        ["gh", "api", endpoint, "-H", "Accept: application/vnd.github.raw"],
        capture_output=True,
    )
    if result.returncode != 0:
        raise SystemExit(f"내려받기 실패: {endpoint}\n{result.stderr.decode()[:300]}")
    return result.stdout


def list_docx(repo: str, path: str) -> list[dict]:
    rows = gh_json(f"repos/{repo}/contents/{path}")
    return [row for row in rows if row["name"].lower().endswith((".docx", ".docm"))]


def fetch(out_dir: Path, repo: str, path: str, *, force: bool = False) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []
    for row in list_docx(repo, path):
        target = out_dir / row["name"]
        if target.exists() and not force:
            saved.append(target)
            continue
        raw = gh_raw(f"repos/{repo}/contents/{path}/{row['name']}")
        target.write_bytes(raw)
        if target.stat().st_size != row["size"]:
            print(f"  크기가 다릅니다: {row['name']} {target.stat().st_size} != {row['size']}",
                  file=sys.stderr)
        saved.append(target)
        print(f"  받음 {target.relative_to(ROOT)} ({target.stat().st_size:,}B)")
    return saved


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)

    tika = fetch(CORPUS / "tika", TIKA_REPO, TIKA_PATH, force=args.force)
    docx = fetch(CORPUS / "python-docx", DOCX_REPO, DOCX_PATH, force=args.force)
    manifest = {
        "sources": [
            {"repo": TIKA_REPO, "path": TIKA_PATH, "license": TIKA_LICENSE,
             "files": len(tika)},
            {"repo": DOCX_REPO, "path": DOCX_PATH, "license": DOCX_LICENSE,
             "files": len(docx)},
        ],
        "total": len(tika) + len(docx),
        "note": "파일은 work/corpus 에만 두고 저장소에 넣지 않는다",
    }
    (WORK / "corpus-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"총 {manifest['total']}개 → {CORPUS.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
