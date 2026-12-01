"""SRT·WebVTT 로 쓰기. 읽을 때와 달리 쓸 때는 문법을 지켜서 쓴다."""

from __future__ import annotations

from pathlib import Path

from .models import Subtitle, to_ts


def to_srt(subtitle: Subtitle, *, markup: bool = True) -> str:
    blocks: list[str] = []
    for number, cue in enumerate(subtitle.cues, start=1):
        lines = [line for line in cue.lines if line.strip()]
        if not markup:
            from .text import strip_markup
            lines = [strip_markup(line) for line in lines]
        body = "\n".join(lines) if lines else ""
        blocks.append(f"{number}\n{to_ts(cue.start, ',')} --> {to_ts(cue.end, ',')}\n{body}")
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def to_vtt(subtitle: Subtitle, *, markup: bool = True) -> str:
    blocks: list[str] = ["WEBVTT", ""]
    for cue in subtitle.cues:
        lines = [line for line in cue.lines if line.strip()]
        if not markup:
            from .text import strip_markup
            lines = [strip_markup(line) for line in lines]
        settings = f" {cue.settings}" if cue.settings else ""
        blocks.append(f"{to_ts(cue.start, '.')} --> {to_ts(cue.end, '.')}{settings}\n" + "\n".join(lines))
    return "\n".join(blocks) + "\n"


def render(subtitle: Subtitle, fmt: str | None = None, *, markup: bool = True) -> str:
    kind = (fmt or subtitle.format or "srt").lower()
    return to_vtt(subtitle, markup=markup) if kind == "vtt" else to_srt(subtitle, markup=markup)


def write(subtitle: Subtitle, path: str | Path, fmt: str | None = None, *, markup: bool = True) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    kind = (fmt or (target.suffix.lstrip(".") or subtitle.format or "srt")).lower()
    text = to_vtt(subtitle, markup=markup) if kind == "vtt" else to_srt(subtitle, markup=markup)
    target.write_text(text, encoding="utf-8", newline="\n")
    return target
