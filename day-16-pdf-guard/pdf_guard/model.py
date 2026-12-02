"""PDF 에서 읽은 사실만 담는다 — 여기에는 판정이 없다.

판정은 `rules.py` 가 한다. 이 파일은 '무엇이 어디에 어떤 색·크기로 있는지'만 적는다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

Pt = float
Rect = tuple[float, float, float, float]


@dataclass(frozen=True)
class Char:
    page: int
    ch: str
    bbox: Rect
    size: float
    color: int
    font: str
    line: int = 0

    @property
    def center(self) -> tuple[float, float]:
        return ((self.bbox[0] + self.bbox[2]) / 2, (self.bbox[1] + self.bbox[3]) / 2)

    @property
    def white(self) -> bool:
        return ((self.color >> 16) & 0xFF) >= 0xF8 and ((self.color >> 8) & 0xFF) >= 0xF8 and (self.color & 0xFF) >= 0xF8


@dataclass(frozen=True)
class Span:
    page: int
    text: str
    bbox: Rect
    size: float
    color: int
    font: str


@dataclass(frozen=True)
class Shape:
    page: int
    bbox: Rect
    fill: tuple[float, float, float] | None
    stroke: tuple[float, float, float] | None
    kind: str
    seqno: int

    @property
    def fill_luma(self) -> float:
        if not self.fill:
            return 1.0
        r, g, b = self.fill
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    @property
    def area(self) -> float:
        return max(0.0, self.bbox[2] - self.bbox[0]) * max(0.0, self.bbox[3] - self.bbox[1])


@dataclass(frozen=True)
class ImageRef:
    page: int
    bbox: Rect
    px_width: int
    px_height: int
    xref: int
    has_mask: bool = False

    @property
    def dpi(self) -> float:
        width_pt = max(1.0, self.bbox[2] - self.bbox[0])
        return self.px_width / (width_pt / 72.0) if self.px_width else 0.0


@dataclass(frozen=True)
class Annot:
    page: int
    kind: str
    rect: Rect
    stroke: tuple[float, float, float] | None = None
    fill: tuple[float, float, float] | None = None
    title: str = ""
    content: str = ""

    @property
    def dark(self) -> bool:
        def luma(color):
            if not color:
                return 1.0
            return 0.2126 * color[0] + 0.7152 * color[1] + 0.0722 * color[2]
        return min(luma(self.stroke), luma(self.fill)) < 0.35


@dataclass(frozen=True)
class FontInfo:
    page: int
    xref: int
    ext: str
    type: str
    basefont: str
    refname: str
    encoding: str
    embedded: bool


@dataclass
class PageFacts:
    number: int
    width: float
    height: float
    rotation: int
    chars: list[Char] = field(default_factory=list)
    spans: list[Span] = field(default_factory=list)
    shapes: list[Shape] = field(default_factory=list)
    images: list[ImageRef] = field(default_factory=list)
    annots: list[Annot] = field(default_factory=list)
    fonts: list[FontInfo] = field(default_factory=list)
    widgets: int = 0

    @property
    def lines(self) -> list[list[Char]]:
        groups: dict[int, list[Char]] = {}
        for char in self.chars:
            groups.setdefault(char.line, []).append(char)
        return [groups[key] for key in sorted(groups)]

    @property
    def text(self) -> str:
        return "\n".join("".join(char.ch for char in line) for line in self.lines)

    @property
    def width_mm(self) -> float:
        return self.width * 25.4 / 72.0

    @property
    def height_mm(self) -> float:
        return self.height * 25.4 / 72.0

    @property
    def area(self) -> float:
        return max(0.0, self.width) * max(0.0, self.height)


@dataclass(frozen=True)
class HiddenText:
    """화면에서는 덮여 보이는데 파일에는 남아 있는 글자."""

    kind: str          # box · annot · image · white
    page: int
    rect: Rect
    chars: int
    sample: str
    flat: bool
    std: float
    mean: float
    cover: str = ""    # 무엇이 덮고 있는지 (색·종류)

    @property
    def visible(self) -> bool:
        return not self.flat


@dataclass(frozen=True)
class SecretHit:
    kind: str
    page: int
    count: int
    sample: str
    rects: tuple[Rect, ...] = ()


@dataclass
class DocFacts:
    path: str
    size_bytes: int
    version: str
    page_count: int
    pages_inspected: int
    metadata: dict[str, str]
    xmp: str
    encrypted: bool
    permissions: int
    attachments: list[str]
    ocgs: list[dict]
    pages: list[PageFacts]
    hidden: list[HiddenText] = field(default_factory=list)
    secrets: list[SecretHit] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    stats: dict[str, object] = field(default_factory=dict)

    @property
    def chars(self) -> int:
        return sum(len(page.chars) for page in self.pages)

    @property
    def text(self) -> str:
        return "\n".join(page.text for page in self.pages)

    @property
    def has_text(self) -> bool:
        return self.chars > 0

    @property
    def complete(self) -> bool:
        return self.pages_inspected >= self.page_count

    def page(self, number: int) -> PageFacts | None:
        for page in self.pages:
            if page.number == number:
                return page
        return None


# ---------------------------------------------------------------- 세는 도구
def rect_area(rect: Rect) -> float:
    return max(0.0, rect[2] - rect[0]) * max(0.0, rect[3] - rect[1])


def rect_contains_rect(outer: Rect, inner: Rect, margin: float = 0.0) -> bool:
    return (inner[0] >= outer[0] + margin and inner[1] >= outer[1] + margin
            and inner[2] <= outer[2] - margin and inner[3] <= outer[3] - margin)


def rect_intersection(a: Rect, b: Rect) -> Rect | None:
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    if x1 <= x0 or y1 <= y0:
        return None
    return (x0, y0, x1, y1)


def union(rects: list[Rect]) -> Rect:
    return (min(r[0] for r in rects), min(r[1] for r in rects),
            max(r[2] for r in rects), max(r[3] for r in rects))


def color_rgb(value: int) -> tuple[int, int, int]:
    return ((value >> 16) & 0xFF, (value >> 8) & 0xFF, value & 0xFF)


def center_in(rect: Rect, char) -> bool:
    cx, cy = char.center
    return rect[0] - 0.5 <= cx <= rect[2] + 0.5 and rect[1] - 0.5 <= cy <= rect[3] + 0.5


def mask(text: str, keep: int = 3) -> str:
    """비밀값을 보고서에 그대로 옮기지 않는다 — 앞 몇 글자만 남기고 가린다."""
    body = re.sub(r"\s+", " ", text).strip()
    if len(body) <= keep:
        return "•" * len(body)
    tail = "•" * min(8, max(1, len(body) - keep))
    return body[:keep] + tail


def mm(pt: float) -> float:
    return pt * 25.4 / 72.0
