#!/usr/bin/env python3
"""최종 mp4 를 다시 열어 스펙·음량·무음·Safe Zone·루프를 확인한다.

    python3 reels/verify.py

프레임은 ffmpeg 로 뽑아 픽셀로 재고, 금지 영역의 밝은 픽셀 수를 센다. 문구를 그리는
`guard()` 와 별개로 **영상 자체**를 재는 것이 목적이다.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
VIDEO = HERE.parent / "reels-day33.mp4"
OUT = HERE / "verify"
SAMPLES = [0.2, 1.2, 2.6, 4.2, 6.4, 8.8, 11.2, 13.2, 15.0, 16.0, 17.4, 19.0, 20.4]
BRIGHT = 90          # 이보다 밝으면 글자·그래픽으로 본다
ZONES = {
    "top20": (0, 0, 1080, 384),
    "bottom35": (0, 1250, 1080, 1920),
    "right_buttons": (860, 900, 1080, 1920),
}


def find_ffmpeg() -> str:
    for candidate in ("ffmpeg", str(Path.home() / ".local/bin/ffmpeg")):
        found = shutil.which(candidate) if "/" not in candidate else candidate
        if found and Path(found).exists():
            return found
    raise SystemExit("ffmpeg 없음")


def probe(path: Path) -> dict:
    result = subprocess.run([
        "ffprobe", "-v", "error", "-show_entries",
        "stream=codec_name,profile,width,height,pix_fmt,r_frame_rate,sample_rate,channels",
        "-show_entries", "format=duration,size", "-of", "json", str(path)],
        capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def loudness(path: Path) -> dict:
    ffmpeg = find_ffmpeg()
    result = subprocess.run([ffmpeg, "-hide_banner", "-nostats", "-i", str(path), "-af",
                             "ebur128=peak=true", "-f", "null", "-"],
                            capture_output=True, text=True, check=False)
    text = result.stderr

    def grab(pattern: str) -> float:
        match = re.search(pattern, text)
        return float(match.group(1)) if match else float("nan")

    return {
        "lufs": grab(r"Integrated loudness:\s*\n\s*I:\s*(-?\d+(?:\.\d+)?)"),
        "true_peak": grab(r"True peak:\s*\n\s*Peak:\s*(-?\+?\d+(?:\.\d+)?)"),
    }


def silence(path: Path) -> list[str]:
    ffmpeg = find_ffmpeg()
    result = subprocess.run([ffmpeg, "-hide_banner", "-nostats", "-i", str(path), "-af",
                             "silencedetect=noise=-50dB:d=0.1", "-f", "null", "-"],
                            capture_output=True, text=True, check=False)
    return [line.strip() for line in result.stderr.splitlines() if "silence_" in line]


def frames(path: Path) -> list[Path]:
    ffmpeg = find_ffmpeg()
    folder = OUT / "frames"
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    saved = []
    for moment in SAMPLES:
        target = folder / f"frame-{moment:.1f}.png"
        subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-ss", f"{moment:.2f}",
                        "-i", str(path), "-frames:v", "1", str(target)], check=True)
        saved.append(target)
    return saved


def zone_counts(image: Image.Image) -> dict[str, int]:
    gray = image.convert("L")
    out = {}
    for name, box in ZONES.items():
        crop = gray.crop(box)
        out[name] = sum(1 for value in crop.getdata() if value > BRIGHT)
    return out


def loop_gap(first: Path, last: Path) -> float:
    a = Image.open(first).convert("RGB")
    b = Image.open(last).convert("RGB")
    diff = 0
    for pa, pb in zip(a.getdata(), b.getdata()):
        diff += abs(pa[0] - pb[0]) + abs(pa[1] - pb[1]) + abs(pa[2] - pb[2])
    return diff / (a.width * a.height * 3)


def main() -> int:
    if not VIDEO.exists():
        raise SystemExit(f"영상이 없습니다: {VIDEO}")
    info = probe(VIDEO)
    streams = {f"v{i}": s for i, s in enumerate(
        [s for s in info["streams"] if s.get("codec_name") in ("h264", "aac")])}
    video = next(s for s in info["streams"] if s.get("codec_name") == "h264")
    audio = next(s for s in info["streams"] if s.get("codec_name") == "aac")
    report = {
        "video": {key: video.get(key) for key in
                  ("codec_name", "profile", "width", "height", "pix_fmt", "r_frame_rate")},
        "audio": {key: audio.get(key) for key in ("codec_name", "profile", "sample_rate",
                                                 "channels")},
        "duration": float(info["format"]["duration"]),
        "size_mb": round(int(info["format"]["size"]) / 1024 / 1024, 2),
        **loudness(VIDEO),
        "silence": silence(VIDEO),
    }
    data = VIDEO.read_bytes()
    report["faststart"] = data.find(b"moov") < data.find(b"mdat")
    saved = frames(VIDEO)
    counts = {path.name: zone_counts(Image.open(path)) for path in saved}
    report["safe_zone"] = counts
    report["safe_zone_max"] = {name: max(c[name] for c in counts.values()) for name in ZONES}
    report["loop_gap"] = round(loop_gap(saved[0], saved[-1]), 2)
    report["frames"] = [str(path) for path in saved]
    (OUT / "verify.json").write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                     encoding="utf-8")
    print(json.dumps({key: report[key] for key in
                      ("video", "audio", "duration", "size_mb", "lufs", "true_peak",
                       "faststart", "safe_zone_max", "loop_gap", "silence")},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
