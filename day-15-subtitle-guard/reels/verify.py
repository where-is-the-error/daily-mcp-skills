#!/usr/bin/env python3
"""릴스 검사 — 길이·코덱·음량·트루피크·앞뒤 무음·Safe Zone 픽셀.

    python3 reels/verify.py                      # mp4 + 오디오 + 대표 프레임
    python3 reels/verify.py --frames 1.6 6.0     # 특정 시각 프레임만 자세히
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_FRAMES = (0.6, 1.4, 3.0, 6.0, 9.5, 13.0, 16.5, 19.0, 20.5, 21.4)

# Safe Zone (1080x1920) — 이 안에는 밝은 픽셀이 없어야 한다
ZONES = {
    "상단 20%": (0, 0, 1080, 384),
    "하단 35%": (0, 1250, 1080, 1920),
    "우측 버튼": (860, 900, 1080, 1920),
}


def find_ffmpeg() -> str:
    for candidate in ("ffmpeg", str(Path.home() / ".local/bin/ffmpeg"), "/workspace/.local/bin/ffmpeg-static"):
        found = shutil.which(candidate) if "/" not in candidate else candidate
        if found and Path(found).exists():
            return found
    raise SystemExit("ffmpeg을 찾을 수 없습니다.")


def stream_info(ffmpeg: str, path: Path) -> dict:
    result = subprocess.run([ffmpeg, "-hide_banner", "-i", str(path)], capture_output=True, text=True)
    text = result.stderr
    info: dict[str, object] = {}
    match = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if match:
        hours, minutes, seconds = match.groups()
        info["duration_s"] = round(int(hours) * 3600 + int(minutes) * 60 + float(seconds), 2)
    video = re.search(r"Stream #0:0.*?: Video: (\w+) \(([^)]+)\).*?, (\d+)x(\d+)", text)
    if video:
        info["video_codec"] = video.group(1)
        info["h264_profile"] = video.group(2)
        info["size"] = f"{video.group(3)}x{video.group(4)}"
    audio = re.search(r"Stream #0:1.*?: Audio: (\w+)[^,]*,\s*(\d+) Hz, (\w+), (\w+)", text)
    if audio:
        info["audio_codec"] = audio.group(1)
        info["audio_rate"] = int(audio.group(2))
        info["audio_layout"] = audio.group(3)
    fps = re.search(r"(\d+(?:\.\d+)?) fps", text)
    if fps:
        info["fps"] = float(fps.group(1))
    return info


def loudness(ffmpeg: str, path: Path) -> dict:
    result = subprocess.run([ffmpeg, "-hide_banner", "-nostats", "-i", str(path),
                             "-af", "ebur128=peak=true", "-f", "null", "-"],
                            capture_output=True, text=True)
    def grab(pattern: str) -> float:
        found = re.search(pattern, result.stderr)
        return float(found.group(1)) if found else float("nan")
    return {
        "lufs": grab(r"Integrated loudness:\s*\n\s*I:\s*(-?\d+(?:\.\d+)?)"),
        "peak_dbtp": grab(r"True peak:\s*\n\s*Peak:\s*(-?\+?\d+(?:\.\d+)?)"),
        "lra": grab(r"Loudness range:\s*\n\s*LRA:\s*(-?\d+(?:\.\d+)?)"),
    }


def silences(ffmpeg: str, path: Path) -> dict:
    result = subprocess.run([ffmpeg, "-hide_banner", "-nostats", "-i", str(path),
                             "-af", "silencedetect=noise=-50dB:d=0.3", "-f", "null", "-"],
                            capture_output=True, text=True)
    starts = [float(value) for value in re.findall(r"silence_start: (-?\d+(?:\.\d+)?)", result.stderr)]
    ends = [float(value) for value in re.findall(r"silence_end: (-?\d+(?:\.\d+)?)", result.stderr)]
    return {"starts": starts, "ends": ends}


def frames(ffmpeg: str, path: Path, times: tuple[float, ...], out_dir: Path) -> list[tuple[float, Path]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    made = []
    for moment in times:
        target = out_dir / f"frame_{moment:05.2f}.png"
        subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-ss", f"{moment:.2f}", "-i", str(path),
                        "-frames:v", "1", str(target)], check=True)
        if target.exists():
            made.append((moment, target))
    return made


def bright_pixels(image_path: Path, threshold: int = 90) -> dict[str, int]:
    image = Image.open(image_path).convert("L")
    out: dict[str, int] = {}
    for name, box in ZONES.items():
        crop = image.crop(box)
        out[name] = sum(1 for value in crop.getdata() if value > threshold)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--video", default=str(ROOT / "reels-day15.mp4"))
    parser.add_argument("--audio", default=str(ROOT / "reels-day15-audio.wav"))
    parser.add_argument("--frames", nargs="*", type=float, default=None)
    parser.add_argument("--threshold", type=int, default=90)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    ffmpeg = find_ffmpeg()
    video = Path(args.video)
    audio = Path(args.audio)
    report: dict[str, object] = {}
    report["video"] = stream_info(ffmpeg, video)
    report["video_loudness"] = loudness(ffmpeg, video)
    report["silence"] = silences(ffmpeg, video)
    if audio.exists():
        report["audio_wav"] = loudness(ffmpeg, audio)

    times = tuple(args.frames) if args.frames else DEFAULT_FRAMES
    made = frames(ffmpeg, video, times, ROOT / "reels" / "verify")
    report["frames"] = {f"{moment:.2f}s": bright_pixels(path, args.threshold) for moment, path in made}
    worst = max((sum(values.values()), moment) for moment, values in
                ((m, report["frames"][f"{m:.2f}s"]) for m, _ in made)) if made else (0, 0)
    report["safe_zone_bright_total"] = worst[0]
    report["safe_zone_worst_frame"] = f"{worst[1]:.2f}s"

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        info = report["video"]
        print(f"영상  {info.get('size')} · {info.get('video_codec')} {info.get('h264_profile', '')} "
              f"· {info.get('fps')}fps · {info.get('duration_s')}s")
        print(f"오디오 {info.get('audio_codec')} {info.get('audio_rate')}Hz {info.get('audio_layout')}")
        print(f"음량  {report['video_loudness']['lufs']:.1f} LUFS · "
              f"트루피크 {report['video_loudness']['peak_dbtp']:+.1f} dBTP · "
              f"LRA {report['video_loudness']['lra']:.1f} LU")
        silence = report["silence"]
        head = silence["starts"][0] if silence["starts"] and silence["starts"][0] <= 0.05 else 0.0
        tail = 0.0
        if silence["starts"] and info.get("duration_s"):
            last = silence["starts"][-1]
            if last > float(info["duration_s"]) - 0.6:
                tail = float(info["duration_s"]) - last
        print(f"무음  앞 {head:.2f}s · 뒤 {tail:.2f}s")
        print(f"Safe Zone 프레임 {len(made)}장 · 금지 영역 밝은 픽셀 최대 {worst[0]} "
              f"({report['safe_zone_worst_frame']})")
        for moment, values in report["frames"].items():
            print(f"  {moment:>7} 상단 {values['상단 20%']:>4} · 하단 {values['하단 35%']:>4}"
                  f" · 우측 {values['우측 버튼']:>4}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
