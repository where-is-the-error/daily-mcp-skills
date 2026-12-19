"""Render a QR module matrix to PNG / SVG — integer pixel modules only."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from .encoder import Symbol


def _rgb(color: tuple[int, int, int] | str) -> tuple[int, int, int]:
    if isinstance(color, str):
        text = color.lstrip("#")
        if len(text) != 6:
            raise ValueError(f"색은 #RRGGBB 로 주세요: {color}")
        return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))
    if len(color) != 3 or any(not 0 <= c <= 255 for c in color):
        raise ValueError(f"색이 아닙니다: {color}")
    return tuple(color)  # type: ignore[return-value]


def matrix_to_image(
    matrix: list[list[bool]],
    scale: int = 8,
    border: int = 4,
    dark: tuple[int, int, int] | str = (0, 0, 0),
    light: tuple[int, int, int] | str = (255, 255, 255),
    transparent: bool = False,
) -> Image.Image:
    """Integer-scaled QR image. ``border`` is the quiet zone in modules."""
    if not isinstance(scale, int) or not 1 <= scale <= 64:
        raise ValueError("scale 은 1~64 정수(모듈당 픽셀)여야 합니다")
    if not isinstance(border, int) or not 0 <= border <= 32:
        raise ValueError("border 는 0~32 정수(모듈)여야 합니다")
    n = len(matrix)
    if n == 0 or any(len(row) != n for row in matrix):
        raise ValueError("정사각 격자가 아닙니다")
    side = (n + border * 2) * scale
    dark_rgb = _rgb(dark)
    light_rgb = _rgb(light)
    if transparent:
        img = Image.new("RGBA", (side, side), light_rgb + (0,))
        pix = img.load()
        for r in range(n):
            for c in range(n):
                if matrix[r][c]:
                    x0 = (c + border) * scale
                    y0 = (r + border) * scale
                    for y in range(y0, y0 + scale):
                        for x in range(x0, x0 + scale):
                            pix[x, y] = dark_rgb + (255,)
        return img
    img = Image.new("RGB", (side, side), light_rgb)
    pix = img.load()
    for r in range(n):
        row = matrix[r]
        y0 = (r + border) * scale
        for c in range(n):
            if row[c]:
                x0 = (c + border) * scale
                for y in range(y0, y0 + scale):
                    for x in range(x0, x0 + scale):
                        pix[x, y] = dark_rgb
    return img


def save_png(symbol: Symbol | list[list[bool]], path: str | Path, **kwargs) -> Path:
    matrix = symbol.matrix if isinstance(symbol, Symbol) else symbol
    img = matrix_to_image(matrix, **kwargs)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "PNG", optimize=False)
    return path


def matrix_to_svg(matrix: list[list[bool]], scale: int = 8, border: int = 4,
                  dark: str = "#000000", light: str = "#ffffff") -> str:
    n = len(matrix)
    side = (n + border * 2) * scale
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {side} {side}" '
             f'width="{side}" height="{side}" shape-rendering="crispEdges">',
             f'<rect width="{side}" height="{side}" fill="{light}"/>',
             f'<path fill="{dark}" d="']
    for r in range(n):
        for c in range(n):
            if matrix[r][c]:
                parts.append(f"M{(c + border) * scale},{(r + border) * scale}h{scale}v{scale}h-{scale}z")
    parts.append('"/></svg>')
    return "".join(parts)
