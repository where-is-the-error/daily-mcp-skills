#!/usr/bin/env python3
"""독립 구현 대조 — 우리 파서의 값이 **fontTools** 와 같은가.

    python3 tools/crosscheck.py

`tools/corpus_probe.py` 가 내려받은 폰트(`/workspace/.tmp-d31/fonts`)를 그대로 쓴다.
이 도구는 **폰트를 읽지 않고** fontTools 에 묻기만 해서, 같은 질문에 두 구현이 같은 답을
하는지 센다: cmap 매핑 집합 · UPM · usWeightClass · fsType · 글리프 수 · 패밀리 이름 ·
한글 음절 수.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from fontTools.ttLib import TTFont

from font_guard.face import Face

CACHE = Path("/workspace/.tmp-d31/fonts")
OUT = Path(__file__).resolve().parent.parent / "work"


def crosscheck_one(path: Path) -> dict:
    ours = Face.load(path)
    theirs = TTFont(str(path), lazy=True)
    their_cmap = theirs.getBestCmap() or {}
    their_map = {code: theirs.getGlyphID(name) for code, name in their_cmap.items()}
    our_map = dict(ours.cmap.mapping) if ours.cmap else {}
    their_upm = theirs["head"].unitsPerEm
    their_weight = theirs["OS/2"].usWeightClass if "OS/2" in theirs else None
    their_fs_type = theirs["OS/2"].fsType if "OS/2" in theirs else None
    their_glyphs = len(theirs.getGlyphOrder())
    their_family = theirs["name"].getDebugName(1)
    their_hangul = sum(1 for code in range(0xAC00, 0xD7A4) if code in their_cmap)
    ours_hangul = sum(1 for code in range(0xAC00, 0xD7A4) if ours.covers(code))
    return {
        "file": path.name,
        "chars": len(our_map),
        "chars_theirs": len(their_map),
        "map_equal": our_map == their_map,
        "chars_diff": sorted(set(our_map) ^ set(their_map))[:6],
        "upm": ours.upm,
        "upm_theirs": their_upm,
        "weight": ours.weight_class,
        "weight_theirs": their_weight,
        "fs_type": ours.fs_type,
        "fs_type_theirs": their_fs_type,
        "glyphs": ours.maxp.num_glyphs if ours.maxp else None,
        "glyphs_theirs": their_glyphs,
        "family": ours.family,
        "family_theirs": their_family,
        "hangul": ours_hangul,
        "hangul_theirs": their_hangul,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", default=str(CACHE))
    args = parser.parse_args(argv)
    files = sorted(Path(args.dir).glob("*"))
    files = [path for path in files if path.suffix in (".woff", ".woff2", ".ttf", ".otf")]
    rows = []
    for path in files:
        try:
            rows.append(crosscheck_one(path))
        except Exception as exc:
            rows.append({"file": path.name, "error": str(exc)})
    ok = [row for row in rows if "error" not in row]
    checks = {
        "files": len(rows),
        "read_both": len(ok),
        "map_equal": sum(1 for row in ok if row["map_equal"]),
        "upm_equal": sum(1 for row in ok if row["upm"] == row["upm_theirs"]),
        "weight_equal": sum(1 for row in ok if row["weight"] == row["weight_theirs"]),
        "fs_type_equal": sum(1 for row in ok if row["fs_type"] == row["fs_type_theirs"]),
        "glyphs_equal": sum(1 for row in ok if row["glyphs"] == row["glyphs_theirs"]),
        "family_equal": sum(1 for row in ok
                           if (row["family"] or "").strip() == (row["family_theirs"] or "").strip()),
        "hangul_equal": sum(1 for row in ok if row["hangul"] == row["hangul_theirs"]),
        "chars_total": sum(row["chars"] for row in ok),
        "chars_equal_files": sum(1 for row in ok if row["chars"] == row["chars_theirs"]),
    }
    OUT.mkdir(exist_ok=True)
    (OUT / "crosscheck.json").write_text(
        json.dumps({"checks": checks, "rows": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    print(f"파일 {checks['files']}개 · 양쪽에서 읽힘 {checks['read_both']}")
    for key, label in (("map_equal", "cmap 매핑 완전 일치"), ("chars_equal_files", "글자 수 일치"),
                       ("upm_equal", "UPM 일치"), ("weight_equal", "무게 일치"),
                       ("fs_type_equal", "fsType 일치"), ("glyphs_equal", "글리프 수 일치"),
                       ("family_equal", "패밀리 이름 일치"), ("hangul_equal", "한글 음절 수 일치")):
        print(f"  {label}: {checks[key]}/{checks['read_both']}")
    print(f"  대조한 글자 {checks['chars_total']:,}개")
    for row in rows:
        if "error" in row:
            print(f"  실패 {row['file']}: {row['error']}")
        elif not row["map_equal"]:
            print(f"  불일치 {row['file']}: {row['chars']} vs {row['chars_theirs']} "
                  f"{row['chars_diff']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
