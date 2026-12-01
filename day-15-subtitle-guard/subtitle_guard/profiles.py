"""세 가지 기준 — 같은 자막도 무엇으로 재느냐에 따라 판정이 뒤집힌다.

기준마다 출처가 다르고, 출처마다 세는 단위가 다르다. 그래서 프로필은 '숫자 묶음'이 아니라
'누가 정한 숫자인지'를 함께 들고 다닌다. `auto` 는 큐의 길이만 보고 고르며, 고른 이유를 말한다.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Iterable

NETFLIX_KO = "https://partnerhelp.netflixstudios.com/hc/en-us/articles/216001127-Korean-Timed-Text-Style-Guide"
NETFLIX_GENERAL = "https://partnerhelp.netflixstudios.com/hc/en-us/articles/217350977-English-USA-Timed-Text-Style-Guide"
BBC = "https://www.bbc.co.uk/accessibility/forproducts/guides/subtitles"


@dataclass(frozen=True)
class Profile:
    key: str
    label: str
    summary: str
    source: str
    source_note: str
    line_units: float
    line_units_latin: float
    max_lines: int
    min_ms: int
    max_ms: int
    min_gap_ms: int
    cps: float
    cps_children: float
    cps_latin: float
    cps_latin_children: float
    severe_factor: float = 1.6

    def limit(self, children: bool = False) -> float:
        return self.cps_children if children else self.cps

    def limit_for(self, value: str, children: bool = False) -> float:
        """한글이 없는 큐는 라틴 기준(자당 1)으로 잰다."""
        from .text import is_latin_heavy
        if is_latin_heavy(value):
            return self.cps_latin_children if children else self.cps_latin
        return self.limit(children)

    def line_for(self, value: str) -> float:
        from .text import is_latin_heavy
        return self.line_units_latin if is_latin_heavy(value) else self.line_units

    def overview(self) -> str:
        return (f"{self.key} · {self.label} — 한글 줄 {self.line_units:g}자/라틴 {self.line_units_latin:g}자"
                f" × {self.max_lines}줄 · 한글 {self.cps:g}자/초(아동 {self.cps_children:g})"
                f"/라틴 {self.cps_latin:g}자/초 · 큐 {self.min_ms}~{self.max_ms}ms · 간격 {self.min_gap_ms}ms")


FILM = Profile(
    key="film",
    label="영화·OTT (Netflix 한국어)",
    summary="드라마·영화처럼 소리를 들으면서 2줄까지 읽는 기준",
    source=NETFLIX_KO,
    source_note=("Netflix 한국어 Timed Text Style Guide: 한 줄 16자(라틴 문자·공백·문장부호 0.5), "
                 "최대 2줄, 성인 12자/초 · 아동 9자/초. 큐 길이·간격은 같은 가이드의 일반 요건"
                 "(최소 20프레임 ≈ 0.833초, 최대 7초, 최소 간격 2프레임)."),
    line_units=16.0,
    line_units_latin=42.0,
    max_lines=2,
    min_ms=833,
    max_ms=7000,
    min_gap_ms=83,
    cps=12.0,
    cps_children=9.0,
    cps_latin=20.0,
    cps_latin_children=17.0,
)

VERTICAL = Profile(
    key="vertical",
    label="세로 9:16 (BBC 세로 기준)",
    summary="숏폼·릴스처럼 세로 화면을 채우는 자막의 상한",
    source=BBC,
    source_note=("BBC Subtitle Guidelines(2026-03 v1.2.5): 세로 9:16 영상은 최대 3줄, "
                 "가로 16:9 의 37자를 세로 90% 폭으로 옮기면 25자. 읽기 속도는 BBC 자체가 "
                 "영어 분당 단어 기준이라, 한국어 상한은 Netflix 한국어 가이드의 12자/초를 빌렸다."),
    line_units=25.0,
    line_units_latin=25.0,
    max_lines=3,
    min_ms=833,
    max_ms=7000,
    min_gap_ms=83,
    cps=12.0,
    cps_children=9.0,
    cps_latin=20.0,
    cps_latin_children=17.0,
)

SHORTS = Profile(
    key="shorts",
    label="쇼츠 실무 (한 줄 14자)",
    summary="한 화면에 한 문장 — 세로 영상 제작 실무에서 쓰는 좁은 기준",
    source="https://github.com/yanghhu/miragea-voiceover-skills/tree/main/skills/koubo-ai-voiceover",
    source_note=("Miragea 세로 자막 스킬: `--preset koubo` 는 큐 하나에 14자, 더 짧게는 12자"
                 "(`--max-chars 12`), 한 줄에 한 문장, 숫자는 읽는 대로 적기. "
                 "읽기 속도 상한은 Netflix 한국어 가이드의 12자/초를 그대로 쓴다."),
    line_units=14.0,
    line_units_latin=40.0,
    max_lines=2,
    min_ms=800,
    max_ms=5000,
    min_gap_ms=83,
    cps=12.0,
    cps_children=9.0,
    cps_latin=20.0,
    cps_latin_children=17.0,
)

PROFILES: dict[str, Profile] = {profile.key: profile for profile in (FILM, VERTICAL, SHORTS)}


def get(key: str) -> Profile:
    cleaned = (key or "auto").strip().lower()
    if cleaned in ("auto", "", "detect"):
        raise ValueError("auto 는 detect() 로 먼저 고릅니다")
    if cleaned not in PROFILES:
        raise KeyError(f"모르는 프로필: {key} — film · vertical · shorts · auto 중 하나")
    return PROFILES[cleaned]


def detect(cues: Iterable) -> tuple[Profile, str]:
    """큐 길이만 보고 기준을 고른다. 영상의 성격(영화인지 쇼츠인지)은 알 수 없다고 말한다."""
    durations = sorted(cue.duration for cue in cues if cue.duration > 0)
    if not durations:
        return FILM, "큐가 없어 영화 기준으로 둠"
    median = durations[len(durations) // 2]
    short_ratio = sum(1 for value in durations if value <= 2600) / len(durations)
    if median <= 2600 or short_ratio >= 0.7:
        return SHORTS, (f"큐 길이 중앙값 {median}ms · 2.6초 이하 비율 {short_ratio:.0%} "
                        f"→ 세로 영상으로 보고 쇼츠 기준")
    return FILM, f"큐 길이 중앙값 {median}ms → 영화 기준"


def resolve(key: str, cues: Iterable) -> tuple[Profile, str]:
    if (key or "auto").strip().lower() in ("auto", "", "detect"):
        return detect(cues)
    return get(key), "프로필을 직접 지정"


def with_children(profile: Profile) -> Profile:
    return replace(profile, cps=profile.cps_children)
