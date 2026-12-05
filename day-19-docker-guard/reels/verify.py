#!/usr/bin/env python3
"""릴스 검사 — 길이·코덱·음량·트루피크·앞뒤 무음·Safe Zone 픽셀.

    python3 reels/verify.py
    python3 reels/verify.py --frames 0.6 1.4 6.0

실패하면 0 이 아닌 코드로 끝난다.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
MP4 = ROOT / "reels-day19.mp4"
DEFAULT_FRAMES = (0.6, 1.4, 3.6, 7.0, 10.5, 12.0, 15.0, 17.2, 19.4, 20.3)

ZONES = {
    "상단 20%": (0, 0, 1080, 384),
    "하단 35%": (0, 1250, 1080, 1920),
    "우측 버튼": (860, 900, 1080, 1920),
}
BRIGHT = 90
ALLOWED = 0


def find_ffmpeg() -> str:
    for candidate in ("ffmpeg", str(Path.home() / ".local/bin/ffmpeg"),
                      "/workspace/.local/bin/ffmpeg-static"):
        found = shutil.which(candidate) if "/" not in candidate else candidate
        if found and Path(found).exists():
            return found
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:  # pragma: no cover
        raise SystemExit(f"ffmpeg을 찾을 수 없습니다: {exc}")


def probe(ffmpeg: str, path: Path) -> dict:
    text = subprocess.run([ffmpeg, "-hide_banner", "-nostats", "-i", str(path)],
                          capture_output=True, text=True).stderr
    info = {}
    match = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if match:
        h, m, s = match.groups()
        info["duration"] = int(h) * 3600 + int(m) * 60 + float(s)
    match = re.search(r"Stream #\d+:\d+.*?Video: (\w+).*?(\d{2,5})x(\d{2,5})", text)
    if match:
        info["codec"], info["width"], info["height"] = match.group(1), int(match.group(2)), int(match.group(3))
    match = re.search(r"Stream #\d+:\d+.*?Audio: (\w+).*?(\d+) Hz, stereo", text)
    if match:
        info["audio"], info["rate"] = match.group(1), int(match.group(2))
    return info


def loudness(ffmpeg: str, path: Path) -> dict:
    result = subprocess.run(
        [ffmpeg, "-hide_banner", "-nostats", "-i", str(path), "-af", "ebur128=peak=true",
         "-f", "null", "-"], capture_output=True, text=True)
    text = result.stderr

    def grab(pattern: str) -> float:
        match = re.search(pattern, text)
        return float(match.group(1)) if match else float("nan")

    return {
        "lufs": grab(r"Integrated loudness:\s*\n\s*I:\s*(-?\d+(?:\.\d+)?)"),
        "peak": grab(r"True peak:\s*\n\s*Peak:\s*(-?\+?\d+(?:\.\d+)?)"),
    }


def silence(ffmpeg: str, path: Path) -> tuple[float, float]:
    result = subprocess.run(
        [ffmpeg, "-hide_banner", "-nostats", "-i", str(path), "-af",
         "silencedetect=noise=-45dB:d=0.1", "-f", "null", "-"], capture_output=True, text=True)
    starts = [float(x) for x in re.findall(r"silence_start: (-?\d+(?:\.\d+)?)", result.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: (-?\d+(?:\.\d+)?)", result.stderr)]
    leading = 0.0
    if starts and starts[0] <= 0.05:
        leading = ends[0] if ends else 0.0
    trailing = 0.0
    if starts and (not ends or len(ends) < len(starts)):
        trailing = 60.0
    return leading, trailing


def extract(ffmpeg: str, path: Path, at: float, out: Path) -> Path:
    subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-ss", f"{at:.2f}", "-i", str(path),
                    "-frames:v", "1", str(out)], check=True)
    return out


def bright_in(image: Image.Image, box: tuple[int, int, int, int]) -> int:
    crop = image.crop(box).convert("L")
    return sum(1 for value in crop.getdata() if value > BRIGHT)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--frames", nargs="*", type=float, default=list(DEFAULT_FRAMES))
    args = parser.parse_args(argv)
    ffmpeg = find_ffmpeg()
    problems: list[str] = []

    info = probe(ffmpeg, MP4)
    print(f"{MP4.name} — {info.get('duration', 0):.2f}초 · {info.get('width')}x{info.get('height')} "
          f"· {info.get('codec')} + {info.get('audio')} {info.get('rate')}Hz "
          f"· {MP4.stat().st_size / 1048576:.2f}MB")
    if not (15 <= info.get("duration", 0) <= 25):
        problems.append(f"길이 {info.get('duration')}초 — 15~25초여야 합니다")
    if (info.get("width"), info.get("height")) != (1080, 1920):
        problems.append(f"해상도 {info.get('width')}x{info.get('height')}")
    if info.get("codec") != "h264" or info.get("audio") != "aac":
        problems.append(f"코덱 {info.get('codec')}/{info.get('audio')}")

    audio = loudness(ffmpeg, MP4)
    print(f"음량 {audio['lufs']:.1f} LUFS · 트루피크 {audio['peak']:+.1f} dBTP")
    if not (-15.5 <= audio["lufs"] <= -13.5):
        problems.append(f"음량 {audio['lufs']} LUFS")
    if audio["peak"] > -1.5:
        problems.append(f"트루피크 {audio['peak']} dBTP")

    leading, trailing = silence(ffmpeg, MP4)
    print(f"앞 무음 {leading:.2f}초 · 뒤 무음 {trailing:.2f}초")
    if leading > 0.05:
        problems.append(f"앞 무음 {leading:.2f}초")
    if trailing > 0.05:
        problems.append(f"뒤 무음 {trailing:.2f}초")

    folder = ROOT / "reels" / "verify"
    folder.mkdir(parents=True, exist_ok=True)
    for at in args.frames:
        path = extract(ffmpeg, MP4, at, folder / f"frame_{at:05.2f}.png")
        image = Image.open(path)
        total = 0
        for name, box in ZONES.items():
            count = bright_in(image, box)
            total += count
        print(f"  {at:>5.2f}초  Safe Zone 밝은 픽셀 {total}")
        if total > ALLOWED:
            problems.append(f"{at:.2f}초 Safe Zone {total}픽셀")

    if problems:
        print("\n실패:")
        for problem in problems:
            print(f"  · {problem}")
        return 1
    print("\n모두 통과")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
