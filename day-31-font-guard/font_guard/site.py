"""Site — CSS 와 글과 폰트 파일을 **한자리에서** 물린 것.

여기서 답하는 질문은 셋이다:

1. 이 사이트가 쓰는 글자를, 이 폰트가 정말 그릴 수 있나? (덮음)
2. 못 그리면 **어디로 넘어가나**? (폴백 사슬 — 마지막은 시스템 폰트, 그건 우리가 모른다)
3. 폰트가 글자를 갖고 있어도 **브라우저가 그 파일을 부르지 않는** 경우가 있나?
   (unicode-range 가 좁아서 — 이때는 다음 폰트가 그린다)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import css as css_mod
from . import text as text_mod
from .face import Face
from .text import HANGUL_SYLLABLES, TextProfile

HINT_RES = {
    "bold": re.compile(r"<(strong|b|h[1-6])\b", re.IGNORECASE),
    "italic": re.compile(r"<(em|i)\b", re.IGNORECASE),
}


@dataclass
class UsageHints:
    bold: int = 0
    italic: int = 0

    @property
    def needs_bold(self) -> bool:
        return self.bold > 0

    @property
    def needs_italic(self) -> bool:
        return self.italic > 0


@dataclass
class Binding:
    rule: css_mod.FaceRule
    path: str | None = None
    face: Face | None = None
    error: str = ""

    @property
    def loaded(self) -> bool:
        return self.face is not None

    @property
    def name(self) -> str:
        return self.face.path if self.face else (self.path or self.rule.urls[:1] and self.rule.urls[0] or "?")


@dataclass
class Site:
    css: css_mod.Stylesheet
    base_dir: Path
    profile: TextProfile
    bindings: list[Binding] = field(default_factory=list)
    hints: UsageHints = field(default_factory=UsageHints)
    text_source: str = ""
    problems: list[str] = field(default_factory=list)
    stacks: list[list[str]] = field(default_factory=list)
    html_text: str = ""
    preloaded: bool = False
    html_path: str | None = None

    # ---------------------------------------------------------------- 열기
    @classmethod
    def load(cls, css_path: str | Path, text: str = "", html_path: str | Path | None = None,
             base_dir: str | Path | None = None) -> "Site":
        css_file = Path(css_path).expanduser()
        sheet = css_mod.load_css(css_file)
        base = Path(base_dir).expanduser() if base_dir else css_file.parent
        hints = UsageHints()
        html_text = ""
        preloaded = False
        if html_path:
            html_file = Path(html_path).expanduser()
            raw = html_file.read_text(encoding="utf-8", errors="replace")
            html_text = text_mod.extract_html_text(raw)
            preloaded = bool(re.search(r'rel=["\']preload["\']', raw, re.IGNORECASE)
                             and re.search(r'as=["\']font["\']', raw, re.IGNORECASE))
            for key, pattern in HINT_RES.items():
                count = len(pattern.findall(raw))
                setattr(hints, key, count)
            if not text:
                text = html_text
            if base_dir is None:
                base = html_file.parent
        profile = text_mod.profile_text(text_mod.load_text(text) if text else "")
        site = cls(css=sheet, base_dir=base, profile=profile, hints=hints,
                   text_source=text, stacks=list(sheet.stacks), html_text=html_text,
                   preloaded=preloaded,
                   html_path=str(html_path) if html_path else None)
        site.problems.extend(sheet.problems)
        site._bind()
        return site

    def _bind(self) -> None:
        for rule in self.css.faces:
            binding = Binding(rule=rule)
            urls = rule.urls
            if not urls:
                binding.error = "src 에 url() 이 없습니다"
                self.bindings.append(binding)
                continue
            remote = [url for url in urls if url.startswith(("http://", "https://", "//"))]
            if remote:
                binding.error = f"원격 주소는 받아오지 않습니다 ({remote[0]})"
                self.bindings.append(binding)
                continue
            target = Path(urls[0])
            if not target.is_absolute():
                target = self.base_dir / target
            binding.path = str(target)
            if not target.exists():
                binding.error = f"파일이 없습니다 ({target.name})"
                self.bindings.append(binding)
                continue
            try:
                binding.face = Face.load(target)
            except Exception as exc:  # 열지 못한 폰트는 '모름'으로 남긴다
                binding.error = f"열지 못했습니다 ({exc})"
            self.bindings.append(binding)

    # ---------------------------------------------------------------- 묻기
    def families(self) -> list[str]:
        return self.css.families()

    def bindings_of(self, family: str) -> list[Binding]:
        key = family.strip().lower()
        return [binding for binding in self.bindings
                if binding.rule.family.strip().lower() == key]

    def loaded_faces(self) -> list[Face]:
        return [binding.face for binding in self.bindings if binding.face]

    def primary_family(self) -> str | None:
        families = self.families()
        if not families:
            return None
        if self.stacks:
            first = [name for name in self.stacks[0]
                     if name.strip().lower() in {family.lower() for family in families}]
            if first:
                return next(family for family in families if family.lower() == first[0].lower())
        return families[0]

    def stack_for(self, family: str) -> list[str]:
        for stack in self.stacks:
            if any(name.strip().lower() == family.strip().lower() for name in stack):
                return stack
        return [family]

    def family_cover(self, family: str, code: int) -> bool:
        for binding in self.bindings_of(family):
            if binding.face and binding.face.covers(code):
                return True
        return False

    def family_covered_by(self, family: str, code: int) -> Binding | None:
        for binding in self.bindings_of(family):
            if binding.face and binding.face.covers(code):
                return binding
        return None

    def reachable(self, binding: Binding, code: int) -> bool:
        """폰트가 글자를 갖고 있고 unicode-range 안에도 있는가(브라우저가 부를 수 있는가)."""
        if not binding.face or not binding.face.covers(code):
            return False
        return binding.rule.covers_codepoint(code)

    def coverage(self, family: str | None = None) -> "Coverage":
        target = family or self.primary_family()
        codes = sorted(self.profile.codepoints)
        covered = [code for code in codes if target and self.family_cover(target, code)]
        covered_set = set(covered)
        missing = [code for code in codes if code not in covered_set]
        groups = {}
        for code in missing:
            kind = text_mod.classify(code)
            groups.setdefault(kind, []).append(code)
        return Coverage(family=target, total=len(codes), covered=covered_set,
                        missing=missing, groups=groups)

    def chain_resolution(self) -> dict[int, str]:
        """글자마다 **실제로 그릴 폰트**가 누구인지 — 사슬 순서대로."""
        family = self.primary_family()
        if not family:
            return {code: "system" for code in self.profile.codepoints}
        stack = self.stack_for(family)
        out: dict[int, str] = {}
        for code in self.profile.codepoints:
            owner = "system"
            for name in stack:
                if self.family_cover(name, code):
                    owner = name
                    break
            out[code] = owner
        return out

    def unreachable_chars(self) -> list[tuple[Binding, list[int]]]:
        """폰트에는 있는데 unicode-range 밖이라 그 파일이 불리지 않는 글자."""
        out = []
        for binding in self.bindings:
            if not binding.face or not binding.rule.unicode_ranges:
                continue
            hidden = [code for code in sorted(self.profile.codepoints)
                      if binding.face.covers(code) and not binding.rule.covers_codepoint(code)]
            if hidden:
                out.append((binding, hidden))
        return out

    def hangul_coverage(self, binding: Binding) -> float | None:
        if not binding.face or not binding.face.cmap:
            return None
        covered = sum(1 for code in range(0xAC00, 0xD7A4) if binding.face.covers(code))
        return covered / HANGUL_SYLLABLES


@dataclass
class Coverage:
    family: str | None
    total: int
    covered: set[int]
    missing: list[int]
    groups: dict[str, list[int]] = field(default_factory=dict)

    @property
    def ratio(self) -> float:
        return 1.0 if self.total == 0 else len(self.covered) / self.total

    @property
    def complete(self) -> bool:
        return not self.missing

    def missing_text(self, limit: int = 12) -> str:
        return text_mod.sample(self.missing, limit)
