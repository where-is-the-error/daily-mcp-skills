"""Read a QR image: find the symbol quad, sample the module grid, read colours.

The geometry is measured, not assumed: a candidate square (OpenCV's quad or the
binary bounding box of the module class) is tried against every valid version
(21–177 modules) and the version whose finder / timing / alignment patterns
match is kept. The sampled grid is then handed to ``decoder`` for the payload.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from . import decoder
from .spec import decode_format, size_to_version


@dataclass
class Geometry:
    found: bool
    method: str | None = None
    quad: tuple[tuple[float, float], ...] | None = None
    n_modules: int | None = None
    version: int | None = None
    module_px: float | None = None
    finder: list[float] | None = None
    timing: float | None = None
    alignment: float | None = None
    margins_px: dict[str, float] | None = None
    quiet_modules: dict[str, float] | None = None
    cropped: list[str] = field(default_factory=list)
    softness: float | None = None
    data_dark_ratio: float | None = None
    rotated_deg: float | None = None
    notes: list[str] = field(default_factory=list)


@dataclass
class FormatInfo:
    level: str | None
    mask: int | None
    word1: int
    word2: int
    dist1: int
    dist2: int
    copies_agree: bool
    dark_module: bool
    version_info_ok: bool | None
    usage: str  # 'format' | 'brute-force' | 'none'
    bch_corrected: bool


@dataclass
class ContrastInfo:
    dark_rgb: tuple[int, int, int]
    light_rgb: tuple[int, int, int]
    dark_lum: float          # relative luminance 0..1 (WCAG)
    light_lum: float
    ratio: float             # WCAG contrast ratio
    inverted: bool           # light modules on a dark background
    dark_saturation: float
    light_saturation: float
    background_from: str     # 'quiet-zone' | 'light-modules'
    threshold: float
    has_alpha: bool
    transparent_background: bool


@dataclass
class DecodeInfo:
    payload: bytes | None
    text: str | None
    encoding: str | None
    segments: list[dict]
    own_ok: bool
    own_error: str | None
    corrected: int
    block_errors: list[int]
    codewords_total: int
    codewords_data: int
    used_capacity: float
    opencv_text: str | None = None
    zbar_text: str | None = None
    zxing_text: str | None = None
    zxing_ec: str | None = None
    opencv_available: bool = True
    zbar_available: bool = True
    zxing_available: bool = True
    decoders_agree: bool | None = None


@dataclass
class ReaderResult:
    path: str | None
    width: int
    height: int
    image_mode: str
    file_bytes: int | None
    geometry: Geometry
    format: FormatInfo | None
    contrast: ContrastInfo | None
    decode: DecodeInfo
    errors: list[str] = field(default_factory=list)
    image: Image.Image | None = field(default=None, repr=False)


# ---------------------------------------------------------------- image loading

def _to_rgb(img: Image.Image) -> tuple[Image.Image, bool, bool]:
    """Return (RGB composite on white, has_alpha, transparent_background)."""
    has_alpha = "A" in img.getbands()
    transparent_bg = False
    if img.mode in ("RGBA", "LA", "PA"):
        rgba = img.convert("RGBA")
        alpha = np.asarray(rgba)[:, :, 3]
        border = np.concatenate([alpha[0, :], alpha[-1, :], alpha[:, 0], alpha[:, -1]])
        transparent_bg = float(np.median(border)) < 128
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        img = Image.alpha_composite(bg, rgba).convert("RGB")
    elif img.mode != "RGB":
        img = img.convert("RGB")
    return img, has_alpha, transparent_bg


def luminance(rgb: np.ndarray) -> np.ndarray:
    """Perceived brightness on a 0..255 scale (Rec. 709 luma)."""
    a = rgb.astype(np.float32)
    return 0.2126 * a[:, :, 0] + 0.7152 * a[:, :, 1] + 0.0722 * a[:, :, 2]


def relative_luminance(rgb: tuple[float, float, float]) -> float:
    def lin(v: float) -> float:
        c = v / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(float(x)) for x in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(rgb_a: tuple[float, float, float], rgb_b: tuple[float, float, float]) -> float:
    la, lb = relative_luminance(rgb_a), relative_luminance(rgb_b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def saturation(rgb: tuple[float, float, float]) -> float:
    mx, mn = max(rgb), min(rgb)
    return 0.0 if mx <= 0 else (mx - mn) / mx


def otsu(values: np.ndarray) -> float:
    """Threshold between a dark and a light cluster (Otsu's method).

    The best separating bin is then widened to the middle of the empty gap, so a
    crisp two-level image gets the midpoint (127.5) rather than the cluster edge.
    """
    arr = np.clip(np.asarray(values, dtype=np.float64), 0, 255.999)
    hist, _ = np.histogram(arr, bins=256, range=(0, 256))
    total = hist.sum()
    if total == 0:
        return 127.5
    sum_all = float((hist * np.arange(256)).sum())
    w_b = 0.0
    sum_b = 0.0
    best = -1.0
    thr = 127
    for t in range(256):
        w_b += hist[t]
        if w_b == 0:
            continue
        w_f = total - w_b
        if w_f == 0:
            break
        sum_b += t * hist[t]
        m_b = sum_b / w_b
        m_f = (sum_all - sum_b) / w_f
        between = w_b * w_f * (m_b - m_f) ** 2
        if between > best:
            best = between
            thr = t
    lo = next((i for i in range(thr, -1, -1) if hist[i] > 0), 0)
    hi = next((i for i in range(thr + 1, 256) if hist[i] > 0), 255)
    return (lo + hi + 1) / 2.0


# ------------------------------------------------------------ function checks

@lru_cache(maxsize=None)
def function_checks(version: int) -> dict:
    """Finder / separator / timing / alignment expectations as numpy masks."""
    from .encoder import template as _template
    from .spec import alignment_centres

    n = 17 + 4 * version
    base, reserved = _template(version)
    base_arr = np.array(base, dtype=bool)
    reserve = np.array(reserved, dtype=bool)

    # Immutable patterns = the template minus format strips, version blocks, dark module.
    immutable = np.zeros((n, n), dtype=bool)
    for r0, c0, r1, c1 in ((0, 0, 8, 9), (0, n - 8, 9, n), (n - 8, 0, n, 9)):
        immutable[r0:r1, c0:c1] = True
    immutable[6, :] = True
    immutable[:, 6] = True
    for r, c in alignment_centres(version):
        immutable[r - 2:r + 3, c - 2:c + 3] = True
    immutable &= reserve
    # Carve out format strip cells that touch finder corners.
    fmt_cells = np.zeros((n, n), dtype=bool)
    for i in range(6):
        fmt_cells[i, 8] = True
    fmt_cells[7, 8] = True
    fmt_cells[8, 8] = True
    fmt_cells[8, 7] = True
    for i in range(9, 15):
        fmt_cells[8, 14 - i] = True
    for i in range(8):
        fmt_cells[8, n - 1 - i] = True
    for i in range(8, 15):
        fmt_cells[n - 15 + i, 8] = True
    fmt_cells[n - 8, 8] = True
    immutable &= ~fmt_cells

    finders = []
    for (r0, c0) in ((0, 0), (0, n - 8), (n - 8, 0)):
        region = np.zeros((n, n), dtype=bool)
        region[r0:r0 + 8, c0:c0 + 8] = True
        region &= reserve
        finders.append((region, base_arr[region]))
    timing = np.zeros((n, n), dtype=bool)
    timing[6, 8:n - 8] = True
    timing[8:n - 8, 6] = True
    align = np.zeros((n, n), dtype=bool)
    for r, c in alignment_centres(version):
        align[r - 2:r + 3, c - 2:c + 3] = True
    return {
        "n": n,
        "finder": finders,
        "timing": (timing, base_arr[timing]),
        "alignment": (align, base_arr[align]) if align.any() else None,
        "immutable": (immutable, base_arr[immutable]),
    }


def _match(matrix: np.ndarray, version: int) -> tuple[list[float], float, float | None, float]:
    checks = function_checks(version)
    finder_scores = []
    for mask, expected in checks["finder"]:
        got = matrix[mask]
        finder_scores.append(float((got == expected).mean()))
    tmask, texp = checks["timing"]
    timing = float((matrix[tmask] == texp).mean()) if tmask.any() else 0.0
    if checks["alignment"] is not None:
        amask, aexp = checks["alignment"]
        alignment = float((matrix[amask] == aexp).mean())
    else:
        alignment = None
    imask, iexp = checks["immutable"]
    overall = float((matrix[imask] == iexp).mean())
    return finder_scores, timing, alignment, overall


# ------------------------------------------------------------------ sampling

def _bilinear(lum: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    h, w = lum.shape
    x = np.clip(x - 0.5, 0, w - 1)
    y = np.clip(y - 0.5, 0, h - 1)
    x0 = np.floor(x).astype(int)
    y0 = np.floor(y).astype(int)
    x1 = np.minimum(x0 + 1, w - 1)
    y1 = np.minimum(y0 + 1, h - 1)
    fx = x - x0
    fy = y - y0
    return (lum[y0, x0] * (1 - fx) * (1 - fy) + lum[y0, x1] * fx * (1 - fy)
            + lum[y1, x0] * (1 - fx) * fy + lum[y1, x1] * fx * fy)


def _grid_points(quad: tuple[tuple[float, float], ...], n: int, offsets=(0.5,)):
    """Module sample coordinates inside a quad (TL, TR, BR, BL).

    Returns (x, y) arrays shaped (rows, row-offsets, cols, col-offsets).
    """
    off = np.asarray(list(offsets), dtype=np.float64)
    coords = (np.arange(n)[:, None] + off[None, :]) / n  # (n, k)
    U = coords.reshape(1, 1, n, len(off))
    V = coords.reshape(n, len(off), 1, 1)
    tl, tr, br, bl = quad
    x = (1 - U) * (1 - V) * tl[0] + U * (1 - V) * tr[0] + U * V * br[0] + (1 - U) * V * bl[0]
    y = (1 - U) * (1 - V) * tl[1] + U * (1 - V) * tr[1] + U * V * br[1] + (1 - U) * V * bl[1]
    return x, y


def sample_quad(lum: np.ndarray, quad, n: int) -> np.ndarray:
    x, y = _grid_points(quad, n)
    return _bilinear(lum, x, y).reshape(n, n)


def _evaluate(quad, lum: np.ndarray, version: int) -> dict | None:
    n = 17 + 4 * version
    values = sample_quad(lum, quad, n)
    thr = otsu(values)
    normal = values <= thr
    scores_normal = _match(normal, version)
    scores_inverted = _match(~normal, version)
    if scores_inverted[3] > scores_normal[3]:
        matrix, scores, inverted = ~normal, scores_inverted, True
    else:
        matrix, scores, inverted = normal, scores_normal, False
    return {"version": version, "n": n, "matrix": matrix, "values": values, "thr": thr,
            "finder": scores[0], "timing": scores[1], "alignment": scores[2], "overall": scores[3],
            "inverted": inverted}


def _acceptable(e: dict) -> bool:
    finder_min = min(e["finder"])
    timing = e["timing"]
    align = e["alignment"]
    if finder_min < 0.80 or timing < 0.65:
        return False
    if align is not None and align < 0.60:
        return False
    return True


def _best_version(quad, lum: np.ndarray, edge_px: float) -> dict | None:
    best = None
    for version in range(1, 41):
        n = 17 + 4 * version
        if edge_px / n < 0.9:
            break
        candidate = _evaluate(quad, lum, version)
        if candidate is None:
            continue
        if not _acceptable(candidate):
            continue
        key = (round(candidate["overall"], 4), -version)
        if best is None or key > best[0]:
            best = (key, candidate)
    return best[1] if best else None


# ------------------------------------------------------------- quad detection

def _bbox_quad(lum: np.ndarray) -> tuple[tuple[tuple[float, float], ...], dict] | None:
    thr = otsu(lum.reshape(-1)[:: max(1, lum.size // 200000)])
    ink = lum <= thr
    border = np.concatenate([ink[0, :], ink[-1, :], ink[:, 0], ink[:, -1]])
    background_is_dark = float(border.mean()) > 0.5
    modules = ~ink if background_is_dark else ink
    rows = np.where(modules.any(axis=1))[0]
    cols = np.where(modules.any(axis=0))[0]
    if len(rows) == 0 or len(cols) == 0:
        return None
    r0, r1 = int(rows[0]), int(rows[-1])
    c0, c1 = int(cols[0]), int(cols[-1])
    w = c1 - c0 + 1
    h = r1 - r0 + 1
    if w < 20 or h < 20:
        return None
    quad = ((float(c0), float(r0)), (float(c1 + 1), float(r0)),
            (float(c1 + 1), float(r1 + 1)), (float(c0), float(r1 + 1)))
    return quad, {"bbox": (c0, r0, c1, r1), "background_is_dark": background_is_dark,
                  "aspect": w / h, "threshold": thr}


def _opencv_quads(rgb: np.ndarray) -> list[tuple[tuple[float, float], ...]]:
    try:
        import cv2  # type: ignore
    except Exception:
        return []
    out = []
    try:
        detector = cv2.QRCodeDetector()
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        ok, points = detector.detect(gray)
        if ok and points is not None:
            pts = np.asarray(points, dtype=np.float64).reshape(-1, 2)
            if len(pts) >= 4:
                pts = pts[:4]
                centre = pts.mean(axis=0)
                order = np.argsort(np.arctan2(pts[:, 1] - centre[1], pts[:, 0] - centre[0]))
                ordered = pts[order]
                # angle sort in image coords goes clockwise from left; try all cyclic starts
                for shift in range(4):
                    q = ordered[np.roll(np.arange(4), -shift)]
                    out.append(tuple((float(p[0]), float(p[1])) for p in q))
    except Exception:
        return []
    return out


def _quad_edge(quad) -> tuple[float, float]:
    tl, tr, br, bl = quad
    top = float(np.hypot(tr[0] - tl[0], tr[1] - tl[1]))
    left = float(np.hypot(bl[0] - tl[0], bl[1] - tl[1]))
    return top, left


def _rotation_deg(quad) -> float:
    tl, tr, _, _ = quad
    dx, dy = tr[0] - tl[0], tr[1] - tl[1]
    return float(np.degrees(np.arctan2(dy, dx)))


# ------------------------------------------------------------------ main entry

def read_image(source: str | Path | Image.Image, *, probe_decoders: bool = True,
               decode_payload: bool = True) -> ReaderResult:
    """Measure, sample and decode one QR image."""
    errors: list[str] = []
    path_str: str | None = None
    file_bytes: int | None = None
    if isinstance(source, (str, Path)):
        path = Path(source)
        path_str = str(path)
        if not path.exists():
            raise FileNotFoundError(str(path))
        file_bytes = path.stat().st_size
        img = Image.open(path)
        img.load()
    else:
        img = source
    img = ImageOps.exif_transpose(img)
    image_mode = img.mode
    width, height = img.size
    rgb_img, has_alpha, transparent_bg = _to_rgb(img)
    rgb = np.asarray(rgb_img)
    lum = luminance(rgb)

    chosen: dict | None = None
    chosen_quad = None
    chosen_method = None
    extra: dict = {}

    bbox_try = _bbox_quad(lum)
    candidates: list[tuple[str, tuple[tuple[float, float], ...], dict]] = []
    if bbox_try is not None:
        quad, info = bbox_try
        top, left = _quad_edge(quad)
        if 0.85 <= info["aspect"] <= 1.18:
            candidates.append(("bbox", quad, info))
    for quad in _opencv_quads(rgb):
        candidates.append(("opencv-quad", quad, {}))
    for quad in _zxing_quads(rgb):
        candidates.append(("zxing-quad", quad, {}))

    for method, quad, info in candidates:
        top, left = _quad_edge(quad)
        edge = min(top, left) if method != "bbox" else max(top, left)
        found = _best_version(quad, lum, edge)
        if found is not None:
            chosen, chosen_quad, chosen_method = found, quad, method
            extra = info
            break

    geometry = Geometry(found=False)
    fmt: FormatInfo | None = None
    contrast: ContrastInfo | None = None
    decode = DecodeInfo(payload=None, text=None, encoding=None, segments=[], own_ok=False,
                        own_error=None, corrected=0, block_errors=[], codewords_total=0,
                        codewords_data=0, used_capacity=0.0)

    if chosen is None:
        errors.append("격자 판독 실패 — QR 기호의 사각형을 찾지 못했습니다 (기울어짐·흐림·여백 없음 등)")
        geometry.notes.append("geometry-not-found")
    else:
        n = chosen["n"]
        version = chosen["version"]
        geometry = Geometry(
            found=True, method=chosen_method, quad=tuple(chosen_quad), n_modules=n, version=version,
            module_px=float(min(_quad_edge(chosen_quad))) / n,
            finder=[round(s, 4) for s in chosen["finder"]],
            timing=round(chosen["timing"], 4),
            alignment=None if chosen["alignment"] is None else round(chosen["alignment"], 4),
            rotated_deg=round(_rotation_deg(chosen_quad), 2),
        )
        # Quiet zone / crop from where the symbol sits inside the image frame.
        xs = [p[0] for p in chosen_quad]
        ys = [p[1] for p in chosen_quad]
        left_px = max(0.0, min(xs))
        top_px = max(0.0, min(ys))
        right_px = max(0.0, width - max(xs))
        bottom_px = max(0.0, height - max(ys))
        mp = geometry.module_px or 1.0
        geometry.margins_px = {"left": round(left_px, 1), "top": round(top_px, 1),
                               "right": round(right_px, 1), "bottom": round(bottom_px, 1)}
        geometry.quiet_modules = {k: round(v / mp, 2) for k, v in geometry.margins_px.items()}
        geometry.cropped = sorted(k for k, v in geometry.margins_px.items() if v < 0.5)
        # Within-module softness: luminance spread between centre and ±quarter-module offsets.
        offsets = [0.5, 0.22, 0.78]
        pts_x, pts_y = _grid_points(chosen_quad, n, offsets)
        samples3 = _bilinear(lum, pts_x, pts_y).reshape(n, len(offsets), n, len(offsets))
        per_module = samples3.max(axis=(1, 3)) - samples3.min(axis=(1, 3))
        scale = max(1.0, abs(float(chosen["values"].max()) - float(chosen["values"].min())))
        geometry.softness = round(float(per_module.mean()) / scale, 4)

        matrix = chosen["matrix"]
        from .encoder import template as _template
        _base, _reserved = _template(version)
        _res = np.array(_reserved, dtype=bool)
        _data_cells = ~_res
        geometry.data_dark_ratio = round(float(matrix[_data_cells].mean()), 4)
        fmt_raw = decoder.read_format_from_matrix(matrix)
        level = fmt_raw["level1"] if fmt_raw["dist1"] <= 3 else None
        mask = fmt_raw["mask1"] if fmt_raw["dist1"] <= 3 else None
        usage = "format" if level is not None else "none"
        if level is None and fmt_raw["level2"] is not None:
            level, mask = fmt_raw["level2"], fmt_raw["mask2"]
            usage = "format"
        decode_result = None
        if decode_payload:
            decode_result, used = decoder.decode_with_recovery(matrix, level, mask)
            if used == "brute-force":
                usage = "brute-force"
                level, mask = decode_result.ecc, decode_result.mask
            decode.own_ok = decode_result.ok
            decode.own_error = decode_result.error
            decode.payload = decode_result.payload
            decode.text = decode_result.text
            decode.encoding = decode_result.encoding
            decode.segments = decode_result.segments
            decode.corrected = decode_result.corrected
            decode.block_errors = decode_result.block_errors
            decode.codewords_total = decode_result.codewords_total
            decode.codewords_data = decode_result.codewords_data
            decode.used_capacity = round(decode_result.used_capacity, 4)
        fmt = FormatInfo(
            level=level, mask=mask, word1=fmt_raw["word1"], word2=fmt_raw["word2"],
            dist1=fmt_raw["dist1"], dist2=fmt_raw["dist2"], copies_agree=fmt_raw["copies_agree"],
            dark_module=fmt_raw["dark_module"], version_info_ok=fmt_raw.get("version_info_ok"),
            usage=usage, bch_corrected=(fmt_raw["dist1"] in (1, 2, 3)) or (fmt_raw["dist2"] in (1, 2, 3)),
        )

        # Contrast: median colour of dark modules vs background (quiet zone, else light modules).
        dark_mask = matrix
        light_mask = ~matrix
        gx, gy = _grid_points(chosen_quad, n)
        sampled_rgb = np.stack(
            [_bilinear(rgb[:, :, ch].astype(np.float64), gx, gy).reshape(n, n) for ch in range(3)],
            axis=-1)
        dark_rgb = np.median(sampled_rgb[dark_mask], axis=0)
        light_rgb = np.median(sampled_rgb[light_mask], axis=0)
        if not geometry.cropped and min(geometry.margins_px.values()) >= 1.0:
            frame = np.zeros((height, width), dtype=bool)
            frame[:2, :] = True
            frame[-2:, :] = True
            frame[:, :2] = True
            frame[:, -2:] = True
            bg_rgb = np.median(rgb[frame], axis=0)
            background_from = "quiet-zone"
        else:
            bg_rgb = light_rgb
            background_from = "light-modules"
        dark_l = relative_luminance(tuple(dark_rgb))
        light_l = relative_luminance(tuple(bg_rgb))
        ratio = (max(dark_l, light_l) + 0.05) / (min(dark_l, light_l) + 0.05)
        inverted = bool(dark_l > light_l)  # "module dark" class is actually brighter than background
        contrast = ContrastInfo(
            dark_rgb=tuple(int(round(v)) for v in dark_rgb),
            light_rgb=tuple(int(round(v)) for v in bg_rgb),
            dark_lum=round(dark_l, 4), light_lum=round(light_l, 4), ratio=round(ratio, 2),
            inverted=inverted, dark_saturation=round(saturation(tuple(dark_rgb)), 3),
            light_saturation=round(saturation(tuple(bg_rgb)), 3),
            background_from=background_from, threshold=round(float(chosen["thr"]), 1),
            has_alpha=has_alpha, transparent_background=transparent_bg,
        )

    if probe_decoders:
        decode.opencv_text, decode.opencv_available = _decode_opencv(rgb)
        decode.zbar_text, decode.zbar_available = _decode_zbar(rgb)
        decode.zxing_text, decode.zxing_ec, decode.zxing_available = _decode_zxing(rgb)
        texts = [t for t in (decode.text, decode.opencv_text, decode.zbar_text, decode.zxing_text)
                 if t is not None]
        if len(texts) >= 2:
            decode.decoders_agree = all(t == texts[0] for t in texts)
        else:
            decode.decoders_agree = None

    return ReaderResult(path=path_str, width=width, height=height, image_mode=image_mode,
                        file_bytes=file_bytes, geometry=geometry, format=fmt, contrast=contrast,
                        decode=decode, errors=errors, image=rgb_img)


def _decode_opencv(rgb: np.ndarray) -> tuple[str | None, bool]:
    try:
        import cv2  # type: ignore
    except Exception:
        return None, False
    try:
        detector = cv2.QRCodeDetector()
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        text, points, _ = detector.detectAndDecode(gray)
        if text:
            return text, True
        # try with inverted image
        text, points, _ = detector.detectAndDecode(255 - gray)
        return (text or None), True
    except Exception:
        return None, True


def _decode_zbar(rgb: np.ndarray) -> tuple[str | None, bool]:
    try:
        from pyzbar import pyzbar  # type: ignore
        from PIL import Image as _Image
    except Exception:
        return None, False
    try:
        found = pyzbar.decode(_Image.fromarray(rgb))
        for item in found:
            if item.type == "QRCODE":
                try:
                    return item.data.decode("utf-8"), True
                except UnicodeDecodeError:
                    return item.data.decode("latin-1"), True
        return None, True
    except Exception:
        return None, False


def _zxing_read(rgb: np.ndarray):
    try:
        import zxingcpp  # type: ignore
        from PIL import Image as _Image
        results = zxingcpp.read_barcodes(_Image.fromarray(rgb))
        return zxingcpp, results
    except Exception:
        return None, None


def _zxis_qr(item) -> bool:
    return "QR" in str(getattr(item, "format", "")).replace(" ", "")


def _decode_zxing(rgb: np.ndarray) -> tuple[str | None, str | None, bool]:
    zxingcpp, results = _zxing_read(rgb)
    if zxingcpp is None:
        return None, None, False
    for item in results or []:
        if _zxis_qr(item):
            text = item.text
            if isinstance(text, bytes):
                text = text.decode("utf-8", "replace")
            return text, getattr(item, "ec_level", None), True
    return None, None, True


def _zxing_quads(rgb: np.ndarray) -> list[tuple[tuple[float, float], ...]]:
    """zxing-cpp's four symbol corners as candidate quads (TL, TR, BR, BL)."""
    zxingcpp, results = _zxing_read(rgb)
    if zxingcpp is None:
        return []
    out = []
    for item in results or []:
        if not _zxis_qr(item):
            continue
        try:
            pos = item.position
            corners = [(float(pos.top_left.x), float(pos.top_left.y)),
                       (float(pos.top_right.x), float(pos.top_right.y)),
                       (float(pos.bottom_right.x), float(pos.bottom_right.y)),
                       (float(pos.bottom_left.x), float(pos.bottom_left.y))]
            for shift in range(4):
                order = corners[shift:] + corners[:shift]
                out.append(tuple(order))
        except Exception:
            continue
    return out
