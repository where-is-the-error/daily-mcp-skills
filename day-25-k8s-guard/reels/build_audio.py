#!/usr/bin/env python3
"""Day 25 릴스 사운드 — 20.5초, 120 BPM, 직접 합성.

    python3 reels/build_audio.py            # reels-day25-audio.wav (loudnorm -15.0 LUFS / ≤ -1.6 dBTP)
    python3 reels/build_audio.py --raw      # 정규화 전 원본

외부 음원은 쓰지 않는다. 마지막에 ffmpeg loudnorm 으로 목표(-15.0 LUFS, 트루피크 -1.6 dBTP)에 맞춘다.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np

SR = 48000
DUR = 20.5
N = int(SR * DUR)
BPM = 120.0
BEAT = 60.0 / BPM

CUTS = (1.6, 5.6, 9.6, 13.6, 16.4, 18.2)
TARGET_I = -15.0
TARGET_TP = -1.6

rng = np.random.default_rng(22)


def buf(seconds: float = DUR) -> np.ndarray:
    return np.zeros(int(SR * seconds), dtype=np.float64)


def add(dst: np.ndarray, src: np.ndarray, at: float, gain: float = 1.0) -> None:
    start = int(at * SR)
    if start >= len(dst) or start < 0:
        return
    end = min(len(dst), start + len(src))
    if end > start:
        dst[start:end] += src[: end - start] * gain


def env_exp(n: int, tau: float) -> np.ndarray:
    return np.exp(-np.arange(n) / SR / tau)


def kick(dur: float = 0.40, f0: float = 150.0, f1: float = 46.0) -> np.ndarray:
    n = int(SR * dur)
    t = np.arange(n) / SR
    freq = f1 + (f0 - f1) * np.exp(-t / 0.04)
    return np.sin(2 * np.pi * np.cumsum(freq) / SR) * env_exp(n, 0.10) * 0.95


def hat(dur: float = 0.05, gain: float = 0.20) -> np.ndarray:
    n = int(SR * dur)
    noise = rng.standard_normal(n)
    return np.diff(noise, prepend=0.0) * env_exp(n, 0.015) * gain


def clap(dur: float = 0.18) -> np.ndarray:
    n = int(SR * dur)
    noise = rng.standard_normal(n)
    return np.diff(noise, prepend=0.0) * env_exp(n, 0.045) * 0.30


def tone(freq: float, dur: float, harmonics=(1.0, 0.4, 0.18), tau: float = 0.5) -> np.ndarray:
    n = int(SR * dur)
    t = np.arange(n) / SR
    out = np.zeros(n)
    for index, weight in enumerate(harmonics, start=1):
        out += weight * np.sin(2 * np.pi * freq * index * t)
    return out * env_exp(n, tau) / 1.6


def sweep(f0: float, f1: float, dur: float, gain: float = 0.14) -> np.ndarray:
    n = int(SR * dur)
    t = np.arange(n) / SR
    freq = f0 + (f1 - f0) * (t / dur) ** 1.6
    return np.sin(2 * np.pi * np.cumsum(freq) / SR) * np.linspace(0, 1, n) ** 2 * gain


def click(dur: float = 0.02, gain: float = 0.18) -> np.ndarray:
    n = int(SR * dur)
    noise = rng.standard_normal(n)
    return noise * env_exp(n, 0.004) * gain


def pad(freqs, dur: float, gain: float = 0.10) -> np.ndarray:
    n = int(SR * dur)
    t = np.arange(n) / SR
    out = np.zeros(n)
    for index, freq in enumerate(freqs):
        out += np.sin(2 * np.pi * freq * t + index * 0.7)
        out += 0.3 * np.sin(2 * np.pi * freq * 2 * t + index)
    return out / len(freqs) * gain * np.minimum(1.0, np.minimum(t / 0.35, (dur - t) / 0.35))


def build() -> tuple[np.ndarray, np.ndarray]:
    left = buf()
    right = buf()

    # 1) 드럼 — 8분 음표 그리드
    step = BEAT / 2
    position = 0.0
    beat_index = 0
    while position < DUR - 0.2:
        energy = 1.0
        if 5.6 <= position < 9.6:
            energy = 0.74
        if 13.6 <= position < 16.4:
            energy = 0.80
        if position >= 18.2:
            energy = 0.9
        if beat_index % 4 == 0:
            add(left, kick(), position, 0.60 * energy)
            add(right, kick(), position, 0.60 * energy)
        if beat_index % 2 == 1:
            add(left, hat(), position, 0.9 * energy)
            add(right, hat(), position + 0.004, 0.75 * energy)
        if beat_index % 8 == 4:
            add(left, clap(), position, 0.7 * energy)
            add(right, clap(), position + 0.006, 0.62 * energy)
        position += step
        beat_index += 1

    # 2) 베이스 — 네 마디 패턴 (A 단조 계열)
    notes = [58.27, 69.30, 51.91, 58.27]
    position = 0.0
    index = 0
    while position < DUR - 0.4:
        root = notes[index % 4]
        add(left, tone(root, 0.34, (1.0, 0.5), tau=0.22), position, 0.30)
        add(right, tone(root, 0.34, (1.0, 0.5), tau=0.22), position + 0.002, 0.28)
        position += BEAT
        index += 1

    # 3) 패드 — 장면마다 코드가 바뀐다
    chords = [
        (0.0, 5.6, (233.08, 277.18, 349.23)),
        (5.6, 9.6, (207.65, 261.63, 311.13)),
        (9.6, 13.6, (185.0, 233.08, 277.18, 349.23)),
        (13.6, 16.4, (174.61, 207.65, 261.63)),
        (16.4, 18.2, (233.08, 293.66, 349.23)),
        (18.2, DUR, (233.08, 277.18, 349.23)),
    ]
    for start, end, freqs in chords:
        block = pad(freqs, end - start, gain=0.16)
        add(left, block, start, 0.9)
        add(right, block, start, 0.85)

    # 4) 장면 전환 — 짧은 상승과 클릭
    for cut in CUTS:
        add(left, sweep(600, 2400, 0.28), cut - 0.30, 0.9)
        add(right, sweep(640, 2600, 0.28), cut - 0.30, 0.85)
        add(left, clap(0.12), cut, 0.45)
        add(right, clap(0.12), cut, 0.40)

    # 5) 훅의 카운터 — 0 → 61, 빠른 틱
    for index in range(20):
        at = 0.14 + index * 0.052
        add(left, click(0.02, 0.16), at, 0.6)
        add(right, click(0.02, 0.14), at + 0.002, 0.55)
    for index, freq in enumerate((415.30, 523.25, 622.25, 830.61)):
        add(left, tone(freq, 0.22, (1.0, 0.3), tau=0.10), 1.10 + index * 0.11, 0.22)
        add(right, tone(freq, 0.22, (1.0, 0.3), tau=0.10), 1.13 + index * 0.11, 0.20)

    # 6) 루프 마무리 — 첫 화면과 같은 음
    add(left, tone(246.94, 1.4, (1.0, 0.4, 0.2), tau=0.9), 18.6, 0.30)
    add(right, tone(246.94, 1.4, (1.0, 0.4, 0.2), tau=0.9), 18.62, 0.28)

    left = np.tanh(left * 1.1)
    right = np.tanh(right * 1.1)
    return left, right


def write_wav(path: Path, left: np.ndarray, right: np.ndarray) -> None:
    peak = max(np.abs(left).max(), np.abs(right).max(), 1e-9)
    scale = 0.92 / peak
    interleaved = np.empty(len(left) * 2, dtype=np.int16)
    interleaved[0::2] = np.clip(left * scale, -1, 1) * 32767
    interleaved[1::2] = np.clip(right * scale, -1, 1) * 32767
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(SR)
        handle.writeframes(interleaved.tobytes())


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


def measure(path: Path) -> dict[str, float]:
    ffmpeg = find_ffmpeg()
    result = subprocess.run(
        [ffmpeg, "-hide_banner", "-nostats", "-i", str(path), "-af", "ebur128=peak=true",
         "-f", "null", "-"], capture_output=True, text=True, check=False)

    def grab(pattern: str) -> float:
        match = re.search(pattern, result.stderr)
        return float(match.group(1)) if match else float("nan")

    return {
        "lufs": grab(r"Integrated loudness:\s*\n\s*I:\s*(-?\d+(?:\.\d+)?)"),
        "peak": grab(r"True peak:\s*\n\s*Peak:\s*(-?\+?\d+(?:\.\d+)?)"),
    }


def main(argv: list[str] | None = None) -> int:
    global TARGET_I
    parser = argparse.ArgumentParser()
    parser.add_argument("--raw", action="store_true")
    parser.add_argument("--target", type=float, default=-15.0, help="목표 음량 (LUFS)")
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent.parent
                                             / "reels-day25-audio.wav"))
    args = parser.parse_args(argv)
    TARGET_I = args.target

    here = Path(__file__).resolve().parent
    raw = here / "audio-raw.wav"
    write_wav(raw, *build())
    before = measure(raw)

    target = Path(args.out)
    ffmpeg = find_ffmpeg()
    if args.raw:
        shutil.copyfile(raw, target)
    else:
        limited = here / "audio-limited.wav"
        subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(raw), "-af",
                        "alimiter=limit=0.32:attack=3:release=70:level=false",
                        "-ar", str(SR), "-ac", "2", str(limited)], check=True)
        probe = subprocess.run(
            [ffmpeg, "-hide_banner", "-nostats", "-i", str(limited), "-af",
             f"loudnorm=I={TARGET_I}:TP={TARGET_TP}:LRA=11:print_format=json", "-f", "null", "-"],
            capture_output=True, text=True, check=False)
        match = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", probe.stderr, re.DOTALL)
        if not match:
            raise SystemExit("loudnorm 1단계 측정 실패")
        measured = json.loads(match.group(0))
        subprocess.run(
            [ffmpeg, "-y", "-loglevel", "error", "-i", str(limited), "-af",
             (f"loudnorm=I={TARGET_I}:TP={TARGET_TP}:LRA=11"
              f":measured_I={measured['input_i']}:measured_TP={measured['input_tp']}"
              f":measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}"
              f":offset={measured['target_offset']}:linear=true"),
             "-ar", str(SR), "-ac", "2", str(target)], check=True)

    after = measure(target)
    for _ in range(4):
        if abs(after["lufs"] - TARGET_I) <= 0.2 and after["peak"] <= -1.5:
            break
        gain = TARGET_I - after["lufs"]
        if after["peak"] + gain > TARGET_TP:
            gain = TARGET_TP - after["peak"]
        if abs(gain) < 0.1:
            break
        temp = target.with_suffix(".tmp.wav")
        subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(target), "-af",
                        f"volume={gain:.2f}dB", "-ar", str(SR), "-ac", "2", str(temp)], check=True)
        temp.replace(target)
        after = measure(target)
    print(f"raw   : {before['lufs']:.1f} LUFS · {before['peak']:+.1f} dBTP")
    print(f"final : {after['lufs']:.1f} LUFS · {after['peak']:+.1f} dBTP")
    print(target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
