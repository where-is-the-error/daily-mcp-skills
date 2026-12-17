"""Face — 파일 하나를 열어 표를 다 읽고, 묻는 말에 답할 수 있게 만든 것.

읽지 못한 표는 `None` 으로 두고 `problems` 에 이유를 적는다. 이 도구는 **열지 못한 폰트를
통과시키지 않는다** — 판정은 '보류'가 되고, 이유가 화면에 남는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import cmap as cmap_mod
from . import glyphs as glyph_mod
from . import names as names_mod
from . import sfnt as sfnt_mod
from . import tables as tables_mod
from .binary import FontError

# CSS font-weight 로 쓸 수 있는 값(100~900). OS/2 usWeightClass 도 같은 눈금을 쓴다.
CSS_WEIGHTS = tuple(range(100, 1000, 100))

WEIGHT_NAMES = {
    100: "Thin", 200: "ExtraLight", 300: "Light", 400: "Regular",
    500: "Medium", 600: "SemiBold", 700: "Bold", 800: "ExtraBold", 900: "Black",
}


@dataclass
class Face:
    path: str
    size_bytes: int
    container: sfnt_mod.Container
    head: tables_mod.Head | None = None
    hhea: tables_mod.Hhea | None = None
    maxp: tables_mod.Maxp | None = None
    os2: tables_mod.OS2 | None = None
    post: tables_mod.Post | None = None
    names: names_mod.Names | None = None
    cmap: cmap_mod.CmapTable | None = None
    fvar: tables_mod.Fvar | None = None
    features: dict[str, list[str]] = field(default_factory=dict)
    advances: list[int] = field(default_factory=list)
    space: glyph_mod.GlyphSpace | None = None
    problems: list[str] = field(default_factory=list)

    # ---------------------------------------------------------------- 열기
    @classmethod
    def load(cls, path: str | Path, collection_index: int = 0) -> "Face":
        file_path = Path(path)
        data = file_path.read_bytes()
        face = cls.from_bytes(data, name=str(file_path), collection_index=collection_index)
        return face

    @classmethod
    def from_bytes(cls, data: bytes, name: str = "<bytes>", collection_index: int = 0) -> "Face":
        container = sfnt_mod.read_container(data, collection_index)
        face = cls(path=name, size_bytes=len(data), container=container)
        for damaged in container.damage:
            face.problems.append(f"용기: {damaged}")
        face._parse()
        return face

    def _parse(self) -> None:
        def attempt(label: str, fn):
            try:
                return fn()
            except FontError as exc:
                self.problems.append(f"{label}: {exc}")
                return None

        head_data = self.container.tables.get("head")
        self.head = attempt("head", lambda: tables_mod.parse_head(head_data)) if head_data else None
        hhea_data = self.container.tables.get("hhea")
        self.hhea = attempt("hhea", lambda: tables_mod.parse_hhea(hhea_data)) if hhea_data else None
        maxp_data = self.container.tables.get("maxp")
        self.maxp = attempt("maxp", lambda: tables_mod.parse_maxp(maxp_data)) if maxp_data else None
        os2_data = self.container.tables.get("OS/2")
        self.os2 = attempt("OS/2", lambda: tables_mod.parse_os2(os2_data)) if os2_data else None
        post_data = self.container.tables.get("post")
        self.post = attempt("post", lambda: tables_mod.parse_post(post_data)) if post_data else None
        name_data = self.container.tables.get("name")
        self.names = attempt("name", lambda: names_mod.parse_name(name_data)) if name_data else None
        cmap_data = self.container.tables.get("cmap")
        self.cmap = attempt("cmap", lambda: cmap_mod.parse_cmap(cmap_data)) if cmap_data else None
        fvar_data = self.container.tables.get("fvar")
        self.fvar = attempt("fvar", lambda: tables_mod.parse_fvar(fvar_data)) if fvar_data else None
        self.features = attempt("GSUB/GPOS", lambda: tables_mod.parse_features(self.container)) or {}
        for missing in sfnt_mod.missing_required(self.container):
            self.problems.append(f"필수 표 '{missing}' 가 없습니다")
        if self.hhea and self.maxp:
            self.advances = attempt(
                "hmtx", lambda: tables_mod.parse_advances(self.container, self.hhea, self.maxp)
            ) or []
        if self.head and self.maxp:
            self.space = attempt(
                "glyf/loca",
                lambda: glyph_mod.read_glyph_space(self.container, self.head, self.maxp),
            )

    # ---------------------------------------------------------------- 신원
    @property
    def family(self) -> str | None:
        return self.names.family if self.names else None

    @property
    def subfamily(self) -> str | None:
        return self.names.subfamily if self.names else None

    @property
    def full_name(self) -> str | None:
        return self.names.text(4) if self.names else None

    @property
    def postscript_name(self) -> str | None:
        return self.names.text(6) if self.names else None

    @property
    def upm(self) -> int | None:
        return self.head.units_per_em if self.head else None

    @property
    def weight_class(self) -> int | None:
        return self.os2.weight_class if self.os2 else None

    @property
    def width_class(self) -> int | None:
        return self.os2.width_class if self.os2 else None

    @property
    def fs_type(self) -> int | None:
        return self.os2.fs_type if self.os2 else None

    @property
    def is_italic(self) -> bool:
        if self.os2 and self.os2.fs_selection & (1 << 0):
            return True
        if self.head and self.head.mac_style & 0x02:
            return True
        text = " ".join(filter(None, [self.subfamily or "", self.full_name or ""])).lower()
        return "italic" in text or "oblique" in text

    @property
    def is_bold(self) -> bool:
        if self.os2 and self.os2.fs_selection & (1 << 5):
            return True
        if self.head and self.head.mac_style & 0x01:
            return True
        return "bold" in (self.subfamily or "").lower()

    @property
    def is_regular(self) -> bool:
        if self.os2 and self.os2.fs_selection & (1 << 6):
            return True
        return (self.subfamily or "").strip().lower() in ("regular", "normal", "")

    @property
    def is_variable(self) -> bool:
        return bool(self.fvar and self.fvar.axes)

    @property
    def axes(self) -> dict[str, tuple[float, float, float]]:
        if not self.fvar:
            return {}
        return {axis.tag: (axis.min_value, axis.default_value, axis.max_value)
                for axis in self.fvar.axes}

    @property
    def wght_range(self) -> tuple[float, float] | None:
        axis = self.fvar.axis("wght") if self.fvar else None
        return (axis.min_value, axis.max_value) if axis else None

    @property
    def format(self) -> str:
        return self.container.format

    @property
    def flavor(self) -> str:
        return self.container.flavor

    @property
    def style_name(self) -> str:
        if self.is_variable:
            return "variable"
        italic = " Italic" if self.is_italic else ""
        weight = WEIGHT_NAMES.get(self.weight_class or 400, str(self.weight_class))
        return f"{weight}{italic}"

    def has(self, table: str) -> bool:
        return self.container.has(table)

    def covers(self, codepoint: int) -> bool:
        return bool(self.cmap and self.cmap.covers(codepoint))

    def summary(self) -> dict:
        """다른 도구·MCP 툴이 그대로 돌려주는 요약(비밀 없음, 경로만)."""
        return {
            "path": self.path,
            "bytes": self.size_bytes,
            "format": self.format,
            "flavor": self.flavor,
            "family": self.family,
            "subfamily": self.subfamily,
            "style": self.style_name,
            "weight_class": self.weight_class,
            "is_variable": self.is_variable,
            "axes": {tag: list(values) for tag, values in self.axes.items()},
            "upm": self.upm,
            "glyphs": self.maxp.num_glyphs if self.maxp else None,
            "mapped_chars": len(self.cmap.mapping) if self.cmap else None,
            "cmap": self.cmap.label if self.cmap else None,
            "fs_type": self.fs_type,
            "tables": sorted(self.container.tables),
            "transformed": list(self.container.transformed),
            "problems": list(self.problems),
        }

    def __str__(self) -> str:  # pragma: no cover - 사람이 읽는 한 줄
        return (f"{self.full_name or self.path} — {self.format} · "
                f"{self.upm} upm · 글자 {len(self.cmap.mapping) if self.cmap else 0}")
