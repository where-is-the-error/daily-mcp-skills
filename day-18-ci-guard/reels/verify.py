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
MP4 = ROOT / "reels-day18.mp4"
DEFAULT_FRAMES = (0.6, 1.4, 3.6, 7.0, 11.0, 15.0, 17.2, 19.2, 20.4)

# Safe Zone (1080x1920) — 이 안에는 밝은 픽셀이 없어야 한다
ZONES = {
    "상단 20%": (0, 0, 1080, 384),
    "하단 35%": (0, 1250, 1080, 1920),
    "우측 버튼": (860, 900, 1080, 1920),
}
BRIGHT = 90          # 이보다 밝은 픽셀을 '문구'로 본다 (배경은 20 안팎)
ALLOWED = 0          # 허용 밝은 픽셀 수


def find_ffmpeg() -> str:
    for candidate in ("ffmpeg", str(Path.home() / ".local/bin/ffmpeg"),
                      "/workspace/.local/bin/ffmpeg-static"):
        found = shutil.which(candidate) if "/" not in candidate else candidate
        if found and Path(found).exists():
            return found
    raise SystemExit("ffmpeg을 찾을 수 없습니다.")


def stream_info(ffmpeg: str, path: Path) -> dict:
    text = subprocess.run([ffmpeg, "-hide_banner", "-i", str(path)],
                          capture_output=True, text=True).stderr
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
    audio = re.search(r"Stream #0:1.*?: Audio: (\w+)[^,]*, (\d+) Hz, (\w+), (\w+)", text)
    if audio:
        info["audio_codec"] = audio.group(1)
        info["audio_rate"] = int(audio.group(2))
        info["audio_layout"] = audio.group(3)
    fps = re.search(r"(\d+(?:\.\d+)?) fps", text)
    if fps:
        info["fps"] = float(fps.group(1))
    return info


def loudness(ffmpeg: str, path: Path) -> dict:
    text = subprocess.run([ffmpeg, "-hide_banner", "-nostats", "-i", str(path), "-af",
                           "ebur128=peak=true", "-f", "null", "-"],
                          capture_output=True, text=True).stderr

    def grab(pattern: str) -> float:
        found = re.search(pattern, text)
        return float(found.group(1)) if found else float("nan")

    return {
        "lufs": grab(r"Integrated loudness:\s*\n\s*I:\s*(-?\d+(?:\.\d+)?)"),
        "peak": grab(r"True peak:\s*\n\s*Peak:\s*(-?\+?\d+(?:\.\d+)?)"),
        "lra": grab(r"Loudness range:\s*\n\s*LRA:\s*(-?\d+(?:\.\d+)?)"),
    }


def silences(ffmpeg: str, path: Path) -> list[tuple[float, float]]:
    text = subprocess.run([ffmpeg, "-hide_banner", "-nostats", "-i", str(path), "-af",
                           "silencedetect=noise=-50dB:d=0.25", "-f", "null", "-"],
                          capture_output=True, text=True).stderr
    starts = [float(value) for value in re.findall(r"silence_start: (-?\d+(?:\.\d+)?)", text)]
    ends = [float(value) for value in re.findall(r"silence_end: (-?\d+(?:\.\d+)?)", text)]
    return list(zip(starts, ends + [float("inf")] * (len(starts) - len(ends))))


def frames(ffmpeg: str, path: Path, times: tuple[float, ...], out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for at in times:
        target = out_dir / f"frame_{at:05.2f}.png"
        subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-ss", f"{at:.2f}", "-i", str(path),
                        "-frames:v", "1", str(target)], check=True)
        paths.append(target)
    return paths


def zone_counts(path: Path) -> dict[str, int]:
    image = Image.open(path).convert("L")
    counts = {}
    for name, (x0, y0, x1, y1) in ZONES.items():
        crop = image.crop((x0, y0, x1, y1))
        counts[name] = sum(1 for value in crop.tobytes() if value > BRIGHT)
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--frames", nargs="*", type=float, default=None)
    args = parser.parse_args(argv)

    ffmpeg = find_ffmpeg()
    problems: list[str] = []
    if not MP4.exists():
        print(f"⚠️ {MP4} 가 없습니다")
        return 2

    info = stream_info(ffmpeg, MP4)
    sound = loudness(ffmpeg, MP4)
    quiet = silences(ffmpeg, MP4)
    print(f"{MP4.name} — {info.get('duration_s')}s · {info.get('size')} · {info.get('fps')}fps"
          f" · {info.get('video_codec')} {info.get('h264_profile')}"
          f" · {info.get('audio_codec')} {info.get('audio_rate')}Hz {info.get('audio_layout')}")
    print(f"음량 {sound['lufs']:.1f} LUFS · 트루피크 {sound['peak']:+.1f} dBTP · LRA {sound['lra']:.1f}")

    duration = float(info.get("duration_s", 0))
    if not 15 <= duration <= 25:
        problems.append(f"길이 {duration}s — 15~25초가 아니다")
    if info.get("size") != "1080x1920":
        problems.append(f"해상도 {info.get('size')} — 1080x1920이 아니다")
    if str(info.get("h264_profile", "")).lower() not in ("high", "main"):
        problems.append(f"H.264 프로파일 {info.get('h264_profile')}")
    if info.get("audio_rate") != 48000:
        problems.append(f"오디오 {info.get('audio_rate')}Hz")
    if str(info.get("audio_layout", "")).lower() not in ("stereo", "stereo(2)"):
        problems.append(f"오디오 채널 {info.get('audio_layout')}")
    if not -15.6 <= sound["lufs"] <= -14.4:
        problems.append(f"음량 {sound['lufs']:.1f} LUFS — -15 내외가 아니다")
    if sound["peak"] > -1.5:
        problems.append(f"트루피크 {sound['peak']:+.1f} dBTP — -1.5 이하여야 한다")

    head = [pair for pair in quiet if pair[0] < 0.5]
    tail = [pair for pair in quiet if pair[0] + 0.01 >= duration - 0.5 or pair[1] == float("inf")]
    print(f"앞 무음 {head or '없음'} · 끝 무음 {tail or '없음'}")
    if head:
        problems.append(f"앞 무음 {head}")
    end_gap = [pair for pair in quiet if pair[1] == float("inf") or pair[1] > duration - 0.3]
    if end_gap:
        problems.append(f"끝 무음 {end_gap}")

    times = tuple(args.frames) if args.frames else DEFAULT_FRAMES
    out_dir = ROOT / "reels" / "verify"
    paths = frames(ffmpeg, MP4, times, out_dir)
    print("Safe Zone (밝은 픽셀 수, 0이어야 함)")
    worst = 0
    for path, at in zip(paths, times):
        counts = zone_counts(path)
        worst = max(worst, sum(counts.values()))
        print(f"  {at:5.2f}s " + " · ".join(f"{name} {count}" for name, count in counts.items()))
    if worst > ALLOWED:
        problems.append(f"Safe Zone 침범 — 밝은 픽셀 {worst}개")

    if problems:
        print()
        print("❌ " + "\n❌ ".join(problems))
        return 1
    print()
    print("✅ 길이·해상도·코덱·음량·트루피크·앞뒤 무음·Safe Zone 모두 통과")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
