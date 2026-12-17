"""테스트용 폰트를 **직접 만든다** — 규칙 하나하나를 정확히 겨냥하기 위해서.

fontTools 의 FontBuilder 로 최소 TTF 를 찍어 내고, 필요한 값(upm·무게·fsType·빈 글리프·
이탤릭·variable 축)만 바꾼다. 실제 폰트를 저장소에 넣지 않아도 되고, 라이선스 문제도 없다.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

KOREAN_TEXT = "안녕하세요 오늘 폰트 검사합니다"
LATIN_TEXT = "The quick brown fox jumps over 0123456789"


def glyph(width: int = 500, contours: int = 1):
    pen = TTGlyphPen(None)
    if contours:
        pen.moveTo((0, 0))
        pen.lineTo((width // 2, 700))
        pen.lineTo((width, 0))
        pen.closePath()
    return pen.glyph()


def make_font(
    path: Path,
    *,
    family: str = "Test Sans",
    subfamily: str = "Regular",
    text: str = LATIN_TEXT,
    upm: int = 1000,
    weight: int = 400,
    fs_type: int = 0,
    italic: bool = False,
    bold: bool = False,
    fixed_pitch: int = 0,
    empty_chars: str = "",
    zero_width_chars: str = "",
    digit_width: int | None = None,
    default_width: int = 600,
    ascent: int = 800,
    descent: int = -200,
    typo_ascent: int | None = None,
    typo_descent: int | None = None,
    typo_line_gap: int = 0,
    win_ascent: int | None = None,
    win_descent: int | None = None,
    license_text: str | None = "Test license",
    license_url: str | None = "https://example.com/license",
    copyright_text: str | None = "Copyright 2026 Test",
    vendor: str = "TEST",
    axes: dict[str, tuple[float, float, float]] | None = None,
    extra_glyphs: int = 0,
    flavor: str | None = None,
    extra_names: dict[int, str] | None = None,
) -> Path:
    chars = sorted(set(text) | set(empty_chars) | set(zero_width_chars))
    spares = [f"x{index}" for index in range(extra_glyphs)]
    order = [".notdef"] + [f"u{ord(ch):04X}" for ch in chars] + spares
    fb = FontBuilder(upm, isTTF=True)
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap({ord(ch): f"u{ord(ch):04X}" for ch in chars})
    glyphs = {".notdef": glyph(500)}
    metrics = {".notdef": (500, 0)}
    for name in spares:
        glyphs[name] = glyph(default_width)
        metrics[name] = (default_width, 0)
    for ch in chars:
        name = f"u{ord(ch):04X}"
        glyphs[name] = glyph(default_width, contours=0 if ch in empty_chars else 1)
        width = 0 if ch in zero_width_chars else default_width
        if digit_width is not None and ch.isdigit():
            width = digit_width
        metrics[name] = (width, 0)
    fb.setupGlyf(glyphs)
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=ascent, descent=descent)
    names = {
        "familyName": family,
        "styleName": subfamily,
        "uniqueFontIdentifier": f"{family}-{subfamily}",
        "fullName": f"{family} {subfamily}",
        "psName": f"{family.replace(' ', '')}-{subfamily.replace(' ', '')}",
        "version": "Version 1.000",
    }
    if copyright_text is not None:
        names["copyright"] = copyright_text
    if license_text is not None:
        names["licenseDescription"] = license_text
    if license_url is not None:
        names["licenseInfoURL"] = license_url
    fb.setupNameTable(names)
    fb.setupOS2(
        sTypoAscender=typo_ascent if typo_ascent is not None else ascent,
        sTypoDescender=typo_descent if typo_descent is not None else descent,
        sTypoLineGap=typo_line_gap,
        usWinAscent=win_ascent if win_ascent is not None else ascent,
        usWinDescent=win_descent if win_descent is not None else -descent,
        usWeightClass=weight,
        fsType=fs_type,
        achVendID=vendor,
        sxHeight=500,
        sCapHeight=700,
    )
    fb.setupPost(isFixedPitch=fixed_pitch)
    fb.setupMaxp()
    font = fb.font
    os2 = font["OS/2"]
    selection = 0
    if italic:
        selection |= 1 << 0
    if bold:
        selection |= 1 << 5
    if not italic and not bold:
        selection |= 1 << 6
    os2.fsSelection = selection
    font["head"].macStyle = (0x01 if bold else 0) | (0x02 if italic else 0)
    if axes:
        from fontTools.ttLib import newTable

        fvar = newTable("fvar")
        font["fvar"] = fvar
        from fontTools.ttLib.tables._f_v_a_r import Axis

        fvar.axes = []
        for tag, (minimum, default, maximum) in axes.items():
            axis = Axis()
            axis.axisTag = tag
            axis.minValue = minimum
            axis.defaultValue = default
            axis.maxValue = maximum
            axis.flags = 0
            axis.axisNameID = 256 + len(fvar.axes)
            fvar.axes.append(axis)
            font["name"].setName(f"{tag} axis", axis.axisNameID, 3, 1, 0x409)
        fvar.instances = []
        fvar.instanceSize = 4 + 4 + 4 + 2
        fvar.axisSize = 20
        fvar.axisCount = len(fvar.axes)
        fvar.instanceCount = 0
        fvar.offsetToData = 16
    if extra_names:
        for name_id, value in extra_names.items():
            font["name"].setName(value, name_id, 3, 1, 0x409)
    if flavor:
        font.flavor = flavor
    font.save(str(path))
    return path


def mutate(source: Path, target: Path, change) -> Path:
    """폰트 표 하나를 고쳐 사본을 만든다 — 규칙 하나를 정확히 겨냥하기 위해."""
    font = TTFont(str(source))
    change(font)
    font.save(str(target))
    return target


def truncate_cmap(source: Path, target: Path, drop: str) -> Path:
    """글자를 지운 사본 — '빠진 글자'를 진짜로 만든다."""
    font = TTFont(str(source))
    cmap = font.getBestCmap()
    for ch in drop:
        cmap.pop(ord(ch), None)
    for table in font["cmap"].tables:
        if table.isUnicode():
            table.cmap = {code: name for code, name in table.cmap.items() if code in cmap}
    font.save(str(target))
    return target


@pytest.fixture(scope="session")
def font_dir(tmp_path_factory) -> Path:
    return tmp_path_factory.mktemp("fonts")


@pytest.fixture()
def latin_font(font_dir) -> Path:
    return make_font(font_dir / "latin.ttf", text=LATIN_TEXT + "·→₩")


@pytest.fixture()
def korean_font(font_dir) -> Path:
    return make_font(font_dir / "korean.ttf", family="Test Hangul", text=KOREAN_TEXT,
                     weight=400, default_width=1000)


@pytest.fixture()
def site_dir(tmp_path) -> Path:
    path = tmp_path / "site"
    path.mkdir()
    return path
