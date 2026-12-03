"""examples/ 를 다시 만든다 — 모두 합성 사진(가짜 이름·좌표)이다.

    python3 tools/make_examples.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import photo_factory as f  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "examples"


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    f.make_gps_jpeg(OUT / "home-gps.jpg")
    f.make_clean_jpeg(OUT / "clean.jpg")
    f.make_png(OUT / "screenshot.png")
    f.make_webp(OUT / "chatshare.webp")
    for path in sorted(OUT.iterdir()):
        print(f"{path.name:20} {path.stat().st_size:>8,}B")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
