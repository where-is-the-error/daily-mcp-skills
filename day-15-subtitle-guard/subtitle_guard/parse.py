"""SRT · WebVTT 읽기. 고치지 않고, 짐작한 것은 전부 `ParseWarning` 으로 남긴다.

두 파일 형식의 문법은 아주 조금 다르지만, 실제로 배포되는 파일은 둘 다 문법에서
조금씩 벗어난다(빈 줄이 큐 안에 들어가거나, 번호가 중복되거나, 시간에 `.` 을 쓰거나).
여기서는 '읽을 수 있는 만큼 읽고, 읽으면서 짐작한 것을 전부 적는다'를 규칙으로 삼는다.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

from .models import Cue, ParseWarning, Scene, Subtitle

TIMING_RE = re.compile(
    r"^\s*(?P<h1>\d{1,4}):(?P<m1>\d{1,2}):(?P<s1>\d{1,2})(?P<sep1>[,.])(?P<ms1>\d{0,3})"
    r"\s*-+>\s*"
    r"(?P<h2>\d{1,4}):(?P<m2>\d{1,2}):(?P<s2>\d{1,2})(?P<sep2>[,.])(?P<ms2>\d{0,3})"
    r"(?P<rest>.*)$"
)
INDEX_RE = re.compile(r"^\s*(\d{1,6})\s*$")
VTT_BLOCK_RE = re.compile(r"^(NOTE|STYLE|REGION)\b")
# SRT 위치 좌표 `X1:040 X2:600 Y1:460 Y2:520` — 시간 줄 뒤에 붙는다.
SRT_COORDS_RE = re.compile(r"^\s*X1:\d+.*$")


def _ms(hours: str, minutes: str, seconds: str, millis: str) -> int:
    frac = int((millis or "0").ljust(3, "0")[:3])
    return (int(hours) * 3600 + int(minutes) * 60 + int(seconds)) * 1000 + frac


def decode_bytes(data: bytes) -> tuple[str, str, str]:
    """바이트 → (텍스트, 인코딩 이름, 정직한 메모).

    확실한 것(BOM·UTF-16)은 확실하다고, 확실하지 않은 것(CP949/EUC-KR 구분)은
    구분할 수 없다고 말한다. 읽을 수 없으면 예외를 올린다.
    """
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", errors="strict"), "utf-8-sig", "BOM 을 떼고 UTF-8 로 읽음"
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return (data.decode("utf-16"), "utf-16", "BOM 으로 UTF-16 임을 확인")
    try:
        return data.decode("utf-8", errors="strict"), "utf-8", ""
    except UnicodeDecodeError:
        pass
    for name, note in (
        ("cp949", "CP949(확장 완성형)로 읽음 — EUC-KR 과 구분할 수 없고, 둘은 이 파일에서 같게 읽힌다"),
        ("cp932", "CP932(일본어)로 읽음 — 한국어 파일이라면 깨져 보일 수 있음"),
        ("cp1252", "CP1252(서유럽)로 읽음 — 어느 코드페이지인지 확실하지 않음"),
    ):
        try:
            text = data.decode(name, errors="strict")
        except UnicodeDecodeError:
            continue
        if name == "cp1252" and _hangul_ratio(text) > 0.02:
            continue
        return text, name, note
    raise UnicodeDecodeError("unknown", data, 0, 1, "어떤 인코딩으로도 읽히지 않음")


def _hangul_ratio(text: str) -> float:
    if not text:
        return 0.0
    hangul = sum(1 for ch in text if "\uac00" <= ch <= "\ud7a3")
    return hangul / len(text)


def detect_format(text: str, name: str = "") -> str:
    head = text.lstrip("\ufeff \t\r\n")[:200]
    if head.startswith("WEBVTT"):
        return "vtt"
    if name.lower().endswith(".vtt"):
        return "vtt"
    return "srt"


def parse_text(text: str, *, fmt: str | None = None, name: str = "",
               encoding: str = "utf-8", encoding_note: str = "") -> Subtitle:
    bom = text.startswith("\ufeff")
    text = text.lstrip("\ufeff")
    newline = "\r\n" if "\r\n" in text else "\n"
    fmt = fmt or detect_format(text, name)
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    warnings: list[ParseWarning] = []
    cues: list[Cue] = []

    i = 0
    pending_identifier = ""
    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()
        if not stripped:
            i += 1
            continue
        if i == 0 and stripped.startswith("WEBVTT"):
            if stripped != "WEBVTT":
                warnings.append(ParseWarning("vtt-header", f"헤더: {stripped[:60]}", 1))
            i += 1
            continue
        if VTT_BLOCK_RE.match(stripped):
            kind = VTT_BLOCK_RE.match(stripped).group(1)  # type: ignore[union-attr]
            start_line = i + 1
            while i < len(lines) and lines[i].strip():
                i += 1
            warnings.append(ParseWarning("vtt-block", f"{kind} 블록은 자막이 아니므로 건너뜀", start_line))
            continue

        match = TIMING_RE.match(raw)
        source_index: int | None = None
        identifier = ""
        if match is None:
            index_match = INDEX_RE.match(raw)
            if index_match is not None and i + 1 < len(lines) and TIMING_RE.match(lines[i + 1]):
                source_index = int(index_match.group(1))
                i += 1
                match = TIMING_RE.match(lines[i])
            elif index_match is not None:
                warnings.append(ParseWarning("stray-index", f"번호 {index_match.group(1)} 뒤에 시간 줄이 없어 건너뜀", i + 1))
                i += 1
                continue
            elif i + 1 < len(lines) and TIMING_RE.match(lines[i + 1]):
                identifier = stripped
                i += 1
                match = TIMING_RE.match(lines[i])
            else:
                warnings.append(ParseWarning("unparsed-line", f"시간 줄이 아니어서 건너뜀: {stripped[:50]}", i + 1))
                i += 1
                continue

        assert match is not None
        start = _ms(match.group("h1"), match.group("m1"), match.group("s1"), match.group("ms1"))
        end = _ms(match.group("h2"), match.group("m2"), match.group("s2"), match.group("ms2"))
        rest = match.group("rest").strip()
        if match.group("sep1") != match.group("sep2"):
            warnings.append(ParseWarning("mixed-separator", "시작과 끝의 소수점 구분자가 다름", i + 1))
        if SRT_COORDS_RE.match(rest):
            rest = ""
            warnings.append(ParseWarning("srt-coords", "SRT 좌표는 버림 (형식이 위치를 담지 못함)", i + 1))
        if rest and rest.startswith("X1"):
            rest = ""
        time_line_no = i + 1
        i += 1

        body: list[str] = []
        while i < len(lines):
            line = lines[i]
            if line.strip():
                if TIMING_RE.match(line) and body:
                    # 빈 줄 없이 다음 큐가 붙어 있는 경우
                    warnings.append(ParseWarning("glued-cues", "빈 줄 없이 다음 큐가 붙어 있음", i + 1))
                    break
                body.append(line)
                i += 1
                continue
            # 빈 줄: 큐 안의 빈 줄인지, 큐의 끝인지 본다
            look = i + 1
            while look < len(lines) and not lines[look].strip():
                look += 1
            if look >= len(lines):
                i = look
                break
            nxt = lines[look]
            if TIMING_RE.match(nxt) or (INDEX_RE.match(nxt) and look + 1 < len(lines) and TIMING_RE.match(lines[look + 1])):
                i = look
                break
            warnings.append(ParseWarning("blank-line-in-cue", "큐 안의 빈 줄을 지움", i + 1))
            i = look

        if not body:
            warnings.append(ParseWarning("cue-empty", "텍스트가 없는 큐", time_line_no))
        cues.append(Cue(start=start, end=end, lines=tuple(body), source_index=source_index,
                        settings=rest, identifier=identifier, line_no=time_line_no))

    if not cues:
        warnings.append(ParseWarning("no-cues", "큐를 하나도 읽지 못함", 0))
    if pending_identifier:
        warnings.append(ParseWarning("identifier", pending_identifier, 0))

    return Subtitle(cues=tuple(cues), format=fmt, encoding=encoding, encoding_note=encoding_note,
                    newline=newline, bom=bom, warnings=tuple(warnings), name=name)


def parse_file(path: str | Path) -> Subtitle:
    from dataclasses import replace

    target = Path(path)
    data = target.read_bytes()
    text, encoding, note = decode_bytes(data)
    sub = parse_text(text, name=target.name, encoding=encoding, encoding_note=note)
    if data.startswith(b"\xef\xbb\xbf"):
        sub = replace(sub, bom=True, warnings=sub.warnings + (
            ParseWarning("bom", "BOM 이 붙어 있음 — UTF-8(BOM 없음)로 다시 쓰는 편이 안전", 1),))
    return sub


def parse_scenes(payload: Iterable[dict] | str | Path) -> tuple[Scene, ...]:
    """장면 표 — `[{"start": 0.0, "end": 3.0, "text": "..."}, ...]` 또는 JSON 파일."""
    import json

    if isinstance(payload, Path):
        data = json.loads(payload.read_text(encoding="utf-8"))
    elif isinstance(payload, str):
        head = payload.lstrip()
        if head.startswith(("{", "[")):
            data = json.loads(payload)
        elif Path(payload).exists():
            data = json.loads(Path(payload).read_text(encoding="utf-8"))
        else:
            raise FileNotFoundError(f"장면 표를 찾을 수 없습니다: {payload[:40]}")
    else:
        data = list(payload)

    if isinstance(data, dict):
        data = data.get("scenes", [])
    scenes: list[Scene] = []
    for item in data:
        if "start_ms" in item:
            start = int(round(float(item["start_ms"])))
            end = int(round(float(item.get("end_ms", start))))
        else:
            start = _scene_ms(item.get("start", 0))
            end = _scene_ms(item.get("end", start))
        scenes.append(Scene(start=start, end=end, text=str(item.get("text", "")),
                            name=str(item.get("name", ""))))
    return tuple(sorted(scenes, key=lambda scene: scene.start))


def _scene_ms(value: float | int | str) -> int:
    if isinstance(value, str) and ":" in value:
        match = TIMING_RE.match(f"{value} --> 00:00:00,000")
        if match:
            return _ms(match.group("h1"), match.group("m1"), match.group("s1"), match.group("ms1"))
    return int(round(float(value) * 1000))
