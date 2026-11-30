#!/usr/bin/env python3
"""렌더된 mp4 를 눈이 아니라 숫자로 검사한다.

    python3 reels/verify.py

1. 컨테이너·코덱·해상도·프레임레이트·길이
2. 음량: 통합 LUFS 와 트루피크 (ebur128)
3. 앞뒤 무음: 첫 0.05초·마지막 0.05초 RMS
4. Safe Zone: 상단 20% · 하단 35% · 우측 버튼 영역에 밝은 픽셀이 없는지 (프레임 표본)
5. 루프: 마지막 프레임과 첫 프레임의 평균 픽셀 차이
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
VIDEO = ROOT / "reels-day14.mp4"
SAMPLES = ROOT / "reels" / "verify"
BRIGHT = 200


def ffmpeg() -> str:
    from shutil import which

    for candidate in ("ffmpeg", str(Path.home() / ".local/bin/ffmpeg"), "/workspace/.local/bin/ffmpeg-static"):
        found = which(candidate) if "/" not in candidate else candidate
        if found and Path(found).exists():
            return found
    raise SystemExit("ffmpeg 없음")


def ffprobe() -> str:
    from shutil import which

    for candidate in ("ffprobe", str(Path.home() / ".local/bin/ffprobe"),
                      "/workspace/.local/bin/ffprobe-static"):
        found = which(candidate) if "/" not in candidate else candidate
        if found and Path(found).exists():
            return found
    raise SystemExit("ffprobe 없음")


def ffprobe_streams() -> dict:
    result = subprocess.run([ffprobe(), "-v", "error", "-print_format", "json",
                             "-show_format", "-show_streams", str(VIDEO)],
                            capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def loudness() -> dict:
    result = subprocess.run([ffmpeg(), "-hide_banner", "-nostats", "-i", str(VIDEO),
                             "-af", "ebur128=peak=true", "-f", "null", "-"],
                            capture_output=True, text=True, check=False)
    def grab(pattern: str) -> float:
        match = re.search(pattern, result.stderr)
        return float(match.group(1)) if match else float("nan")

    return {
        "integrated_lufs": grab(r"Integrated loudness:\s*\n\s*I:\s*(-?\d+(?:\.\d+)?)"),
        "true_peak_dbtp": grab(r"True peak:\s*\n\s*Peak:\s*(-?\+?\d+(?:\.\d+)?)"),
    }


def audio_rms() -> dict:
    raw = ROOT / "reels" / "verify-audio.wav"
    subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-i", str(VIDEO),
                    "-vn", "-ac", "2", "-ar", "48000", str(raw)], check=True)
    with wave.open(str(raw), "rb") as handle:
        rate = handle.getframerate()
        frames = np.frombuffer(handle.readframes(handle.getnframes()), dtype=np.int16)
    frames = frames.astype(np.float64) / 32768.0
    window = int(rate * 0.05)
    lead = frames[:window]
    tail = frames[-window:]
    raw.unlink(missing_ok=True)
    return {
        "lead_rms_0_05s": round(float(np.sqrt(np.mean(lead ** 2))), 5),
        "tail_rms_last_0_05s": round(float(np.sqrt(np.mean(tail ** 2))), 5),
        "lead_peak": round(float(np.max(np.abs(lead))), 5),
        "tail_peak": round(float(np.max(np.abs(tail))), 5),
    }


def safe_zone(frames: int = 22) -> dict:
    SAMPLES.mkdir(parents=True, exist_ok=True)
    duration = 21.5
    stay = max(0, int(duration * 30) - 1)
    indices = [round(index * stay / (frames - 1)) for index in range(frames)]
    worst = {"top": 0, "bottom": 0, "right": 0}
    for index in indices:
        path = SAMPLES / f"f_{index:04d}.jpg"
        subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-i", str(VIDEO),
                        "-vf", f"select='eq(n\\,{index})'", "-vframes", "1", "-q:v", "2", str(path)],
                       check=True)
        image = np.asarray(Image.open(path).convert("RGB"), dtype=np.int16)
        luma = (image[:, :, 0] * 299 + image[:, :, 1] * 587 + image[:, :, 2] * 114) // 1000
        top = int((luma[0:384, :] >= BRIGHT).sum())
        bottom = int((luma[1250:1920, :] >= BRIGHT).sum())
        right = int((luma[900:1920, 860:1080] >= BRIGHT).sum())
        worst["top"] = max(worst["top"], top)
        worst["bottom"] = max(worst["bottom"], bottom)
        worst["right"] = max(worst["right"], right)
    return {"frames_sampled": frames, "threshold_luma": BRIGHT,
            "max_bright_pixels_top_0_384": worst["top"],
            "max_bright_pixels_bottom_1250_1920": worst["bottom"],
            "max_bright_pixels_right_860_1080_y_900_1920": worst["right"]}


def loop_gap() -> float:
    first = SAMPLES / "loop_first.png"
    last = SAMPLES / "loop_last.png"
    total = int(21.5 * 30) - 1
    subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-i", str(VIDEO), "-vframes", "1", str(first)], check=True)
    subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-i", str(VIDEO), "-vf", f"select='eq(n\\,{total})'",
                    "-vframes", "1", str(last)], check=True)
    a = np.asarray(Image.open(first).convert("RGB"), dtype=np.int16)
    b = np.asarray(Image.open(last).convert("RGB"), dtype=np.int16)
    return round(float(np.abs(a - b).mean()), 2)


def main() -> int:
    streams = ffprobe_streams()
    video = next(item for item in streams["streams"] if item["codec_type"] == "video")
    audio = next((item for item in streams["streams"] if item["codec_type"] == "audio"), {})
    fps = video["r_frame_rate"].split("/")
    measured = {
        "video": VIDEO.name,
        "duration_s": round(float(streams["format"]["duration"]), 3),
        "width": video["width"],
        "height": video["height"],
        "fps": round(int(fps[0]) / int(fps[1]), 2),
        "video_codec": f"{video['codec_name']} {video.get('profile', '')} {video.get('pix_fmt', '')}".strip(),
        "audio_codec": f"{audio.get('codec_name', '')} {audio.get('profile', '')} "
                       f"{audio.get('sample_rate', '')} Hz {audio.get('channels', '')}ch",
        "audio_bitrate": int(audio.get("bit_rate") or 0),
        "size_bytes": VIDEO.stat().st_size,
    }
    measured.update(loudness())
    measured.update(audio_rms())
    measured["safe_zone_check"] = safe_zone()
    measured["loop_frame_mean_diff"] = loop_gap()
    out = ROOT / "reels" / "measure.json"
    out.write_text(json.dumps(measured, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(measured, ensure_ascii=False, indent=1))
    problems = []
    if not 15 <= measured["duration_s"] <= 25:
        problems.append("길이 15~25초 아님")
    if measured["integrated_lufs"] > -15:
        problems.append("LUFS -15 초과")
    if measured["true_peak_dbtp"] > -1.5:
        problems.append("트루피크 -1.5 dBTP 초과")
    if measured["lead_rms_0_05s"] < 0.001 or measured["tail_rms_last_0_05s"] < 0.001:
        problems.append("앞/뒤 무음")
    if any(measured["safe_zone_check"][key] for key in
           ("max_bright_pixels_top_0_384", "max_bright_pixels_bottom_1250_1920",
            "max_bright_pixels_right_860_1080_y_900_1920")):
        problems.append("Safe Zone 밝은 픽셀")
    if problems:
        print("\n실패: " + ", ".join(problems))
        return 1
    print("\n통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
