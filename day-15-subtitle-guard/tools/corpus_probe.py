#!/usr/bin/env python3
"""실제 공개 자막으로 재 보기 — archive.org 에서 SRT 를 받아 우리 도구로 잰다.

    python3 tools/corpus_probe.py --limit 24 --out tools/corpus-stats.json
    python3 tools/corpus_probe.py --keep-dir scratch/corpus     # 받은 파일을 남긴다

받은 자막 파일은 저장소에 넣지 않는다(저작권이 있는 대사가 들어 있다). 세는 것만 남긴다.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import statistics
import sys
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from subtitle_guard import profiles, text as textmod  # noqa: E402
from subtitle_guard.audit import audit as run_audit  # noqa: E402
from subtitle_guard.fix import lost_words, plan as build_plan  # noqa: E402
from subtitle_guard.parse import decode_bytes, parse_text  # noqa: E402

SEARCH = "https://archive.org/advancedsearch.php"
META = "https://archive.org/metadata/"
DOWNLOAD = "https://archive.org/download/"


def _get(url: str, timeout: int = 30) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "subtitle-guard-probe/0.1"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def search(query: str, rows: int) -> list[str]:
    params = urllib.parse.urlencode(
        [("q", query), ("fl[]", "identifier"), ("rows", str(rows)), ("page", "1"), ("output", "json")])
    payload = json.loads(_get(f"{SEARCH}?{params}"))
    return [doc["identifier"] for doc in payload["response"]["docs"]]


def subtitle_files(identifier: str, limit: int = 4) -> list[dict]:
    payload = json.loads(_get(f"{META}{identifier}/files"))
    out = []
    for item in payload.get("result", payload.get("files", [])):
        name = item.get("name", "")
        if name.lower().endswith((".srt", ".vtt")) and int(item.get("size", 0) or 0) <= 2_000_000:
            out.append({"name": name, "size": int(item.get("size", 0) or 0)})
    out.sort(key=lambda item: item["size"])
    return out[:limit]


def download(identifier: str, name: str) -> bytes:
    quoted = "/".join(urllib.parse.quote(part) for part in name.split("/"))
    return _get(f"{DOWNLOAD}{identifier}/{quoted}", timeout=60)


@dataclass
class FileStat:
    identifier: str
    name: str
    bytes: int
    encoding: str
    format: str
    cues: int
    span_ms: int
    units: float
    cps_mean: float
    cps_max: float
    over_cps: int
    severe: int
    line_over: int
    line_count_over: int
    overlaps: int
    short_cues: int
    profile: str
    mode: str
    score: int
    verdict: str
    fixed_score: int = 0
    fixed_block: int = 0
    block: int = 0
    warn: int = 0
    notes: list[str] = field(default_factory=list)


def measure(identifier: str, name: str, data: bytes) -> FileStat | None:
    try:
        text, encoding, _ = decode_bytes(data)
        subtitle = parse_text(text, name=name, encoding=encoding)
    except Exception:
        return None
    if len(subtitle.cues) < 3:
        return None
    profile, _ = profiles.resolve("auto", subtitle.cues)
    report = run_audit(subtitle, profile)
    values: list[float] = []
    over = severe = short = 0
    for cue in subtitle.cues:
        if cue.blank or cue.duration <= 0:
            continue
        limit = profile.limit_for(cue.text)
        value = textmod.cps(textmod.measure_units(cue.text), cue.duration)
        if cue.duration <= 500:
            short += 1
        if cue.duration >= 50:
            values.append(value)
            if value > limit:
                over += 1
            if value > limit * profile.severe_factor:
                severe += 1
    plan_ = build_plan(subtitle, profile)
    fixed_report = run_audit(plan_.fixed, profile)
    line_over = sum(1 for cue in subtitle.cues for line in cue.lines
                    if textmod.measure_units(line) > profile.line_for(line))
    line_count_over = sum(1 for cue in subtitle.cues if len(cue.lines) > profile.max_lines)
    ordered = sorted(subtitle.cues, key=lambda cue: cue.start)
    overlaps = sum(1 for a, b in zip(ordered, ordered[1:]) if b.start < a.end)
    counts = report.counts()
    korean = sum(1 for cue in subtitle.cues if textmod.syllables(cue.text))
    durations = sorted(cue.duration for cue in subtitle.cues if cue.duration > 0)
    median_duration = durations[len(durations) // 2] if durations else 0
    sizes = sorted(textmod.measure_units(cue.text) for cue in subtitle.cues)
    median_units = sizes[len(sizes) // 2] if sizes else 0
    tiny = sum(1 for cue in subtitle.cues if cue.duration < 200)
    tiny_share = tiny / len(subtitle.cues) if subtitle.cues else 0
    if tiny_share > 0.2:
        mode = "malformed"
    elif median_duration < 500 or median_units < 4:
        mode = "word-level"
    else:
        mode = "cue-level"
    return FileStat(
        identifier=identifier, name=name, bytes=len(data), encoding=encoding, format=subtitle.format,
        cues=len(subtitle.cues), span_ms=subtitle.span,
        units=round(sum(textmod.measure_units(cue.text) for cue in subtitle.cues), 1),
        cps_mean=round(statistics.mean(values), 2) if values else 0.0,
        cps_max=round(max(values), 2) if values else 0.0,
        over_cps=over, severe=severe, line_over=line_over, line_count_over=line_count_over,
        overlaps=overlaps, short_cues=short, profile=profile.key, mode=mode, score=report.score,
        verdict=report.verdict, fixed_score=fixed_report.score,
        fixed_block=fixed_report.counts()["block"], block=counts["block"], warn=counts["warn"],
        notes=[f"measured_cues={len(values)}", f"korean_cues={korean}",
               f"lost_words={len(lost_words(subtitle, plan_.fixed))}",
               f"median_ms={median_duration}", f"median_units={median_units:.1f}"],
    )


KOREAN_QUERIES = (
    "language:(Korean) AND format:(SubRip)",
    "title:(korean drama) AND mediatype:(movies)",
    "subject:(korean) AND mediatype:(movies)",
)


def korean_candidates(limit: int) -> list[tuple[str, str]]:
    """이름에 `.ko.` 가 붙은 한국어 자막 파일 — 자동 자막이 대부분이다."""
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    for query in KOREAN_QUERIES:
        if len(found) >= limit:
            break
        for identifier in search(query, rows=40):
            if len(found) >= limit:
                break
            try:
                payload = json.loads(_get(f"{META}{identifier}/files"))
            except Exception:
                continue
            for item in payload.get("result", payload.get("files", [])):
                name = item.get("name", "")
                if not name.lower().endswith((".srt", ".vtt")):
                    continue
                if not re.search(r"\.(ko|kor)([-_.])", name, re.I):
                    continue
                if int(item.get("size", 0) or 0) < 500:
                    continue
                if name in seen:
                    continue
                seen.add(name)
                found.append((identifier, name))
                if len(found) >= limit:
                    break
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=20, help="내려받을 자막 파일 수")
    parser.add_argument("--out", default=str(ROOT / "tools" / "corpus-stats.json"))
    parser.add_argument("--keep-dir", default="", help="받은 파일을 남길 폴더")
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args(argv)

    random.seed(args.seed)
    quotas = [
        ("영화·방송", "format:(SubRip) AND mediatype:(movies)", args.limit // 2),
        ("한국어 항목", "language:(Korean) AND format:(SubRip)", args.limit // 3),
        ("TV 자동 자막", "collection:(tvarchive) AND format:(SubRip)", max(2, args.limit // 6)),
    ]
    keep = Path(args.keep_dir) if args.keep_dir else None
    if keep:
        keep.mkdir(parents=True, exist_ok=True)

    stats: list[FileStat] = []
    tried = 0
    for label, query, quota in quotas:
        identifiers = search(query, rows=quota * 4)
        got = 0
        for identifier in identifiers:
            if got >= quota:
                break
            try:
                files = subtitle_files(identifier)
            except Exception:
                continue
            for item in files:
                if got >= quota:
                    break
                tried += 1
                try:
                    data = download(identifier, item["name"])
                except Exception:
                    continue
                if keep:
                    target = keep / re.sub(r"[^A-Za-z0-9._-]", "_", identifier + "__" + item["name"])
                    target.write_bytes(data)
                result = measure(identifier, item["name"], data)
                if result is None:
                    continue
                result.notes.insert(0, f"source={label}")
                stats.append(result)
                got += 1

    for identifier, name in korean_candidates(max(4, args.limit // 4)):
        try:
            data = download(identifier, name)
        except Exception:
            continue
        if keep:
            target = keep / re.sub(r"[^A-Za-z0-9._-]", "_", identifier + "__" + name)
            target.write_bytes(data)
        result = measure(identifier, name, data)
        if result is None:
            continue
        result.notes.insert(0, "source=한국어 자동 자막")
        stats.append(result)

    if not stats:
        print("표본을 하나도 받지 못했습니다 (네트워크 확인)")
        return 1

    def source_of(item: Stat) -> str:
        for value in item.notes:
            if value.startswith("source="):
                return value.split("=", 1)[1]
        return ""

    korean = [item for item in stats if source_of(item).startswith("한국어")]
    cue_level = [item for item in stats if item.mode == "cue-level" and not source_of(item).startswith("한국어")]
    word_level = [item for item in stats if item.mode == "word-level"]
    total_cues = sum(item.cues for item in cue_level)
    def note(item, key):
        for value in item.notes:
            if value.startswith(f"{key}="):
                return value.split("=", 1)[1]
        return "0"

    measured = sum(int(note(item, "measured_cues")) for item in cue_level)
    korean_files = sum(1 for item in cue_level if int(note(item, "korean_cues")) > 0)
    over = sum(item.over_cps for item in cue_level)
    severe = sum(item.severe for item in cue_level)
    short = sum(item.short_cues for item in cue_level)
    overlaps = sum(item.overlaps for item in cue_level)
    line_over = sum(item.line_over for item in cue_level)
    line_count = sum(item.line_count_over for item in cue_level)
    encodings: dict[str, int] = {}
    for item in stats:
        encodings[item.encoding] = encodings.get(item.encoding, 0) + 1

    summary = {
        "files": len(stats),
        "cue_level_files": len(cue_level),
        "word_level_files": len(word_level),
        "malformed_files": sum(1 for item in stats if item.mode == "malformed"),
        "cues": total_cues,
        "span_hours": round(sum(item.span_ms for item in cue_level) / 3_600_000, 2),
        "encodings": encodings,
        "measured_cues": measured,
        "korean_files": korean_files,
        "cps_over": over,
        "cps_over_pct": round(over / measured * 100, 1) if measured else 0,
        "cps_severe": severe,
        "cps_severe_pct": round(severe / measured * 100, 1) if measured else 0,
        "under_500ms": short,
        "under_500ms_pct": round(short / total_cues * 100, 1) if total_cues else 0,
        "overlaps": overlaps,
        "line_over": line_over,
        "line_count_over": line_count,
        "mean_cps": round(statistics.mean(item.cps_mean for item in cue_level), 2) if cue_level else 0,
        "median_file_cps_max": round(statistics.median(item.cps_max for item in cue_level), 2) if cue_level else 0,
        "files_over_limit": sum(1 for item in cue_level if item.cps_max > 12),
        "score_before": round(statistics.mean(item.score for item in cue_level), 1) if cue_level else 0,
        "score_after": round(statistics.mean(item.fixed_score for item in cue_level), 1) if cue_level else 0,
        "files_with_block": sum(1 for item in cue_level if item.block),
        "files_with_block_after": sum(1 for item in cue_level if item.fixed_block),
        "profiles": {key: sum(1 for item in cue_level if item.profile == key) for key in ("film", "vertical", "shorts")},
        "tried": tried,
        "korean": {
            "files": len(korean),
            "cues": sum(item.cues for item in korean),
            "cps_over_pct": round(sum(item.over_cps for item in korean)
                                  / max(1, sum(int(note(item, "measured_cues")) for item in korean)) * 100, 1),
            "score_before": round(statistics.mean(item.score for item in korean), 1) if korean else 0,
            "score_after": round(statistics.mean(item.fixed_score for item in korean), 1) if korean else 0,
            "files_with_block": sum(1 for item in korean if item.block),
            "files_with_block_after": sum(1 for item in korean if item.fixed_block),
            "median_ms": round(statistics.median([int(note(item, "median_ms")) for item in korean]), 0) if korean else 0,
        },
        "lost_words_total": sum(int(note(item, "lost_words")) for item in stats),
    }

    Path(args.out).write_text(json.dumps({"summary": summary,
                                          "files": [item.__dict__ for item in stats]},
                                         ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print()
    for item in sorted(stats, key=lambda value: (value.mode != "cue-level", -value.cps_max))[:14]:
        print(f"{item.cps_max:>6.1f}/s {item.cues:>5}큐 {item.profile:<8} {item.mode:<9} "
              f"{item.score:>3}→{item.fixed_score:<3} {item.encoding:<9} {item.identifier[:32]:<32} {item.name[:28]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
