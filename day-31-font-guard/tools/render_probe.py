#!/usr/bin/env python3
"""그려 봐서 확인 — 우리가 '있다/없다'고 한 글자를 **PIL(FreeType)이 실제로 그리는지**.

    python3 tools/render_probe.py

파서 두 개가 같은 지도를 읽었다고 해도, 그 지도가 화면과 맞는지는 별개다. 여기서는 글자마다
PIL 로 그려 .notdef(U+10FFFD)와 **같은 그림**이 나오는지 본다 — 같으면 두부, 다르면 그려진 것.

우리가 '있다'고 한 글자가 두부로 나오면 그건 우리 오판이다. 반대도 센다.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import ImageFont

from font_guard.face import Face

CACHE = Path("/workspace/.tmp-d31/fonts")
TEXT_JSON = Path("/workspace/.tmp-d31/texts.json")
OUT = Path(__file__).resolve().parent.parent / "work"
SIZE = 48
NOTDEF = "\U0010FFFD"


def render_map(font: ImageFont.FreeTypeFont, codes: list[int]) -> dict[int, bytes]:
    out = {}
    for code in codes:
        try:
            out[code] = bytes(font.getmask(chr(code)))
        except Exception:
            out[code] = b""
    return out


def probe_one(path: Path, codes: list[int]) -> dict:
    face = Face.load(path)
    pil = ImageFont.truetype(str(path), SIZE)
    notdef = bytes(pil.getmask(NOTDEF))
    notdef_blank = not notdef.strip(b"\x00")
    masks = render_map(pil, codes)
    ours = {code: face.covers(code) for code in codes}
    drawn = {code: masks[code] != notdef for code in codes}
    agree = sum(1 for code in codes if ours[code] == drawn[code])
    false_covered = [code for code in codes if ours[code] and not drawn[code]]
    false_missing = [code for code in codes if not ours[code] and drawn[code]]
    # .notdef 와 같은 그림인데 우리는 '있다'고 한 경우, 그 글리프가 정말 비었는지도 본다
    empty_but_covered = []
    if face.space and face.space.available and face.cmap:
        for code in false_covered:
            gid = face.cmap.mapping.get(code)
            if gid and face.space.is_empty(gid):
                empty_but_covered.append(code)
    return {
        "file": path.name,
        "chars": len(codes),
        "notdef_blank": notdef_blank,
        "agree": agree,
        "false_covered": len(false_covered),
        "false_covered_sample": false_covered[:6],
        "false_covered_empty_glyph": len(empty_but_covered),
        "false_missing": len(false_missing),
        "false_missing_sample": false_missing[:6],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fonts", type=int, default=15)
    parser.add_argument("--chars", type=int, default=600)
    args = parser.parse_args(argv)
    files = [path for path in sorted(CACHE.glob("*"))
             if path.suffix in (".woff", ".woff2", ".ttf", ".otf")
             and "subset" not in path.name][:args.fonts]

    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    from font_guard import text as text_mod

    root = Path(__file__).resolve().parent.parent.parent
    corpus = "\n".join(path.read_text(encoding="utf-8", errors="replace")
                       for path in sorted(root.glob("day-*/instagram-caption.md")))
    profile = text_mod.profile_text(corpus)
    codes = sorted(profile.codepoints)[:args.chars]
    codes += [0xAC00, 0xD7A3, 0x1F600, 0x2764, 0x20, 0x00A0]

    rows = [probe_one(path, codes) for path in files]
    usable = [row for row in rows if not row["notdef_blank"]]
    checks = {
        "fonts": len(rows),
        "notdef_blank_fonts": len(rows) - len(usable),
        "chars_checked": sum(row["chars"] for row in usable),
        "agree": sum(row["agree"] for row in usable),
        "false_covered": sum(row["false_covered"] for row in usable),
        "false_covered_empty_glyph": sum(row["false_covered_empty_glyph"] for row in usable),
        "false_missing": sum(row["false_missing"] for row in usable),
    }
    OUT.mkdir(exist_ok=True)
    (OUT / "render.json").write_text(json.dumps({"checks": checks, "rows": rows},
                                                ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"폰트 {checks['fonts']}개(그중 .notdef 가 빈 폰트 {checks['notdef_blank_fonts']}개 제외) · "
          f"글자 {checks['chars_checked']:,}회 · 일치 {checks['agree']:,}")
    print(f"  우리 '있음' → 실제 두부 {checks['false_covered']}회 "
          f"(그중 글리프가 빈 것 {checks['false_covered_empty_glyph']}회)")
    print(f"  우리 '없음' → 실제로 그려짐 {checks['false_missing']}회")
    for row in usable:
        if row["false_covered"] or row["false_missing"]:
            print(f"  {row['file']}: 있음→두부 {row['false_covered']} "
                  f"{row['false_covered_sample']} / 없음→그려짐 {row['false_missing']} "
                  f"{row['false_missing_sample']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
