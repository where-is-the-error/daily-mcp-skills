#!/usr/bin/env python3
"""최종 MP4 검사 — 규격·음량·무음·Safe Zone 을 **최종 파일에서** 다시 잰다.

    python3 reels/verify.py            # 통과하면 exit 0
    python3 reels/verify.py --frames 10   # 대표 프레임 10장도 뽑는다

Safe Zone 밝은 픽셀 검사는 '문구가 없는 영역'을 확인하는 것이다.
- 상단 20% (y 0~383)
- 하단 35% (y 1251~1919)
- 우측 버튼 (x 861~1079, y 901~1919)
배경 그라디언트·먼지(dust)는 어두워서 임계값(밝기 118) 아래다.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
MP4 = HERE.parent / "reels-day31.mp4"
POSTER = HERE.parent / "reels-day31-poster.png"
FRAMES = HERE / "verify" / "frames"

TIMES = (1.2, 3.0, 6.0, 7.4, 11.2, 13.0, 15.0, 17.0, 19.4, 20.4)
THRESHOLD = 118


def ffprobe(path: Path) -> dict:
    out = subprocess.run([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration,size:stream=codec_name,profile,width,height,r_frame_rate,sample_rate,channels",
        "-of", "json", str(path)], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def loudness(path: Path) -> dict:
    out = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
                          "-af", "ebur128=peak=true", "-f", "null", "-"],
                         capture_output=True, text=True)
    text = out.stderr
    summary = text.split("Summary:")[-1]
    values = {}
    for line in summary.splitlines():
        line = line.strip()
        if line.startswith("I:"):
            values["lufs"] = float(line.split()[1])
        elif line.startswith("Peak:"):
            values["peak"] = float(line.split()[1])
    return values


def silence(path: Path) -> dict:
    out = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
                          "-af", "silencedetect=noise=-50dB:d=0.1", "-f", "null", "-"],
                         capture_output=True, text=True)
    starts = [line for line in out.stderr.splitlines() if "silence_start" in line]
    ends = [line for line in out.stderr.splitlines() if "silence_end" in line]
    head = 0.0
    tail = 0.0
    for line in starts:
        at = float(line.split("silence_start:")[1].split()[0])
        if at <= 0.15:
            head = at
    for line in ends:
        at = float(line.split("silence_end:")[1].split()[0])
        tail = at
    tail_volume = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-sseof", "-0.25", "-i", str(path),
         "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True)
    mean = None
    for line in tail_volume.stderr.splitlines():
        if "mean_volume:" in line:
            mean = float(line.split("mean_volume:")[1].split("dB")[0].strip())
    return {"silence_starts": len(starts), "silence_ends": len(ends), "head": head,
            "tail_mean_db": mean, "tail_silent": mean is not None and mean <= -50.0}


def bright_pixels(image: Image.Image, box) -> int:
    x0, y0, x1, y1 = box
    crop = image.crop((x0, y0, x1, y1)).convert("L")
    histogram = crop.histogram()
    return sum(histogram[value] for value in range(THRESHOLD, 256))


def safe_zone_frames(times=TIMES) -> list[dict]:
    FRAMES.mkdir(parents=True, exist_ok=True)
    rows = []
    for moment in times:
        target = FRAMES / f"frame-{moment:.1f}.png"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{moment:.2f}",
                        "-i", str(MP4), "-frames:v", "1", str(target)], check=True)
        image = Image.open(target).convert("RGB")
        rows.append({
            "t": moment,
            "top": bright_pixels(image, (0, 0, 1080, 384)),
            "bottom": bright_pixels(image, (0, 1250, 1080, 1920)),
            "right": bright_pixels(image, (860, 900, 1080, 1920)),
            "path": str(target),
        })
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--frames", type=int, default=0)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    if not MP4.exists():
        print(f"없습니다: {MP4}", file=sys.stderr)
        return 2
    meta = ffprobe(MP4)
    video = next(s for s in meta["streams"] if s["codec_name"] == "h264")
    audio = next(s for s in meta["streams"] if s["codec_name"] == "aac")
    duration = float(meta["format"]["duration"])
    loud = loudness(MP4)
    quiet = silence(MP4)
    frames = safe_zone_frames()
    data = open(MP4, "rb").read()
    faststart = data.find(b"moov") < data.find(b"mdat") and data.find(b"moov") > 0

    checks = {
        "duration_15_25": 15.0 <= duration <= 25.0,
        "size": video["width"] == 1080 and video["height"] == 1920,
        "fps_30": video["r_frame_rate"] == "30/1",
        "h264_high": video["profile"] == "High",
        "aac_48k_stereo": audio["sample_rate"] == "48000" and audio["channels"] == 2,
        "faststart": faststart,
        "lufs": -15.5 <= loud.get("lufs", -99) <= -14.0,
        "true_peak": loud.get("peak", 99) <= -1.5,
        "head_not_silent": quiet["head"] <= 0.15,
        "tail_not_silent": not quiet.get("tail_silent", False),
        "safe_top": all(row["top"] == 0 for row in frames),
        "safe_bottom": all(row["bottom"] == 0 for row in frames),
        "safe_right": all(row["right"] == 0 for row in frames),
        "poster": POSTER.exists(),
    }
    if args.json:
        print(json.dumps({"duration": duration, "loudness": loud,
                          "silence": quiet, "frames": frames, "checks": checks},
                         ensure_ascii=False, indent=1))
    else:
        print(f"{MP4.name} — {duration:.2f}s · {video['width']}x{video['height']} · "
              f"{video['codec_name']} {video['profile']} · "
              f"aac {audio['sample_rate']}Hz {audio['channels']}ch · "
              f"{int(meta['format']['size']) / 1024:.0f}KB")
        print(f"음량 {loud.get('lufs', 0):.1f} LUFS · 트루피크 {loud.get('peak', 0):+.1f} dBTP · "
              f"앞 무음 {quiet['head']:.2f}s · 뒤 0.25s 평균 "
              f"{quiet['tail_mean_db']:.1f}dB")
        for moment, row in zip(TIMES, frames):
            print(f"  {moment:5.1f}s  상단 {row['top']:4d} · 하단 {row['bottom']:4d} · "
                  f"우측 {row['right']:4d}")
        print("")
        for name, ok in checks.items():
            print(f"  {'PASS' if ok else 'FAIL'}  {name}")
        if args.frames:
            print("")
            print("프레임 — " + ", ".join(row["path"] for row in frames[:args.frames]))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
