"""Camera simulation — will this code still read after a phone takes a picture of it?

The image is pushed through deterministic degradations (downscale to N pixels per
module, defocus blur, JPEG quality 40, a 12° tilt, washed-out contrast) and three
decoders are asked what they see: this package's own grid reader, OpenCV's
QRCodeDetector and zxing-cpp when installed. A decoder counts only when its text
equals the payload read from the original.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter

from . import reader

DEFAULT_SCALES = (1, 2, 3, 4, 5, 6, 8)


@dataclass
class Trial:
    condition: str
    module_px: float | None
    own: bool = False
    opencv: bool = False
    zxing: bool = False

    @property
    def any_ok(self) -> bool:
        return self.own or self.opencv or self.zxing

    @property
    def all_ok(self) -> bool:
        return self.own and self.opencv and self.zxing

    def as_dict(self) -> dict:
        return {"condition": self.condition, "module_px": self.module_px, "own": self.own,
                "opencv": self.opencv, "zxing": self.zxing, "any_ok": self.any_ok}


@dataclass
class ProbeResult:
    tested: bool
    reason: str | None = None
    original_module_px: float | None = None
    trials: list[Trial] = field(default_factory=list)
    min_module_px_clean: int | None = None
    decoders_available: dict = field(default_factory=dict)

    def trial(self, condition: str) -> Trial | None:
        return next((t for t in self.trials if t.condition == condition), None)


def _decoders_available() -> dict:
    out = {"own": True, "opencv": False, "zxing": False}
    try:
        import cv2  # noqa: F401
        out["opencv"] = True
    except Exception:
        pass
    try:
        import zxingcpp  # noqa: F401
        out["zxing"] = True
    except Exception:
        pass
    return out


def _try_decode(img: Image.Image, expected: str | None) -> tuple[bool, bool, bool]:
    """(own, opencv, zxing) — each True only when its text equals the expected payload."""
    rgb = np.asarray(img.convert("RGB"))
    own_ok = False
    try:
        res = reader.read_image(img.convert("RGB"), probe_decoders=False)
        if res.decode.own_ok and (expected is None or res.decode.text == expected):
            own_ok = True
    except Exception:
        own_ok = False
    cv_text, cv_avail = reader._decode_opencv(rgb)
    opencv_ok = bool(cv_avail and cv_text is not None and (expected is None or cv_text == expected))
    zx_text, _, zx_avail = reader._decode_zxing(rgb)
    zxing_ok = bool(zx_avail and zx_text is not None and (expected is None or zx_text == expected))
    return own_ok, opencv_ok, zxing_ok


def _resized(img: Image.Image, factor: float) -> Image.Image:
    w, h = img.size
    return img.resize((max(1, round(w * factor)), max(1, round(h * factor))), Image.LANCZOS)


def _rotate(img: Image.Image, degrees: float, fill: tuple[int, int, int]) -> Image.Image:
    return img.rotate(degrees, resample=Image.BICUBIC, expand=True, fillcolor=fill)


def run_probe(img: Image.Image, module_px: float, expected: str | None,
              scales: tuple[int, ...] = DEFAULT_SCALES, include_effects: bool = True) -> ProbeResult:
    """Degrade the image deterministically and record which decoders still read it."""
    if not module_px or module_px <= 0:
        return ProbeResult(tested=False, reason="모듈 크기를 알 수 없어 카메라 시험을 건너뜁니다")
    rgb = img.convert("RGB")
    available = _decoders_available()
    result = ProbeResult(tested=True, original_module_px=round(module_px, 3),
                         decoders_available=available)
    for target in scales:
        factor = target / module_px
        if factor > 1.0:
            continue  # do not enlarge: only shrinking mimics distance
        small = _resized(rgb, factor)
        own, cv, zx = _try_decode(small, expected)
        result.trials.append(Trial(f"clean@{target}px", float(target), own, cv, zx))
    clean = [t for t in result.trials if t.condition.startswith("clean@") and t.any_ok]
    result.min_module_px_clean = int(min(t.module_px for t in clean)) if clean else None
    if include_effects and module_px >= 3.0:
        base_px = max(3.0, min(4.0, float(round(module_px))))
        factor = base_px / module_px
        base = _resized(rgb, factor) if factor < 1.0 else rgb
        bg = _background(img)
        effects = [
            ("blur@4px", base, lambda im: im.filter(ImageFilter.GaussianBlur(radius=0.9))),
            ("jpeg40@4px", base, _jpeg),
            ("tilt12@4px", base, lambda im: _rotate(im, 12.0, bg)),
            ("washed@4px", base, lambda im: ImageEnhance.Contrast(im).enhance(0.45)),
        ]
        for name, src, op in effects:
            try:
                degraded = op(src)
            except Exception:
                continue
            own, cv, zx = _try_decode(degraded, expected)
            result.trials.append(Trial(name, float(base_px), own, cv, zx))
    return result


def _jpeg(img: Image.Image) -> Image.Image:
    import io
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=40)
    buf.seek(0)
    return Image.open(buf).convert("RGB")


def _background(img: Image.Image) -> tuple[int, int, int]:
    arr = np.asarray(img.convert("RGB"))
    frame = np.concatenate([arr[0, :], arr[-1, :], arr[:, 0], arr[:, -1]])
    med = np.median(frame, axis=0).astype(int)
    return int(med[0]), int(med[1]), int(med[2])


def summarize(result: ProbeResult) -> str:
    if not result.tested:
        return f"카메라 시험: 건너뜀 — {result.reason}"
    lines = [f"카메라 시험 (원본 모듈 {result.original_module_px}px, 디코더: "
             f"own{'·opencv' if result.decoders_available['opencv'] else ''}"
             f"{'·zxing' if result.decoders_available['zxing'] else ''})"]
    for t in result.trials:
        marks = f"own {'O' if t.own else '-'} · opencv {'O' if t.opencv else '-'} · zxing {'O' if t.zxing else '-'}"
        lines.append(f"  {t.condition:<12} {marks}" + ("  성공" if t.any_ok else "  실패"))
    lines.append(f"  깨끗한 축소에서 읽히는 최소 모듈: {result.min_module_px_clean}px")
    return "\n".join(lines)
