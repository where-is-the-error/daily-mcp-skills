"""픽셀 비교 — '지웠더니 사진이 달라졌다'를 눈이 아니라 숫자로 확인한다.

JPEG 는 메타데이터 칸을 빼도 엔트로피 데이터(SOS~EOI)가 그대로라 디코드한 픽셀이
완전히 같아야 한다. 회전 보정처럼 다시 인코딩한 경우에만 '거의 같다'(평균 차이)로
비교하고, 그 사실을 보고서에 적는다.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

TRANSPOSE = {2: "FLIP_LEFT_RIGHT", 3: "ROTATE_180", 4: "FLIP_TOP_BOTTOM",
             5: "TRANSPOSE", 6: "ROTATE_270", 7: "TRANSVERSE", 8: "ROTATE_90"}


class PixelError(ValueError):
    pass


def _pil(data: bytes):
    try:
        from PIL import Image
    except ImportError as exc:  # pragma: no cover
        raise PixelError("Pillow 가 없어 픽셀을 비교할 수 없습니다") from exc
    try:
        return Image.open(io.BytesIO(data))
    except Exception as exc:
        raise PixelError(f"이미지를 열지 못했습니다: {exc}") from exc


def decode(data: bytes):
    import numpy as np
    img = _pil(data)
    return np.asarray(img.convert("RGB"), dtype=np.uint8)


@dataclass
class PixelDiff:
    same: bool
    shape_before: tuple[int, ...]
    shape_after: tuple[int, ...]
    mean_abs: float
    max_abs: int
    compared_px: int

    def line(self) -> str:
        if self.same:
            return f"픽셀 동일 (0/255 차이 · {self.compared_px:,}px)"
        return (f"픽셀 평균 차이 {self.mean_abs:.2f}/255 · 최대 {self.max_abs} "
                f"· {self.compared_px:,}px")


def compare(a: bytes, b: bytes) -> PixelDiff:
    import numpy as np
    x = decode(a)
    y = decode(b)
    if x.shape != y.shape:
        return PixelDiff(False, x.shape, y.shape, 255.0, 255, 0)
    diff = np.abs(x.astype(int) - y.astype(int))
    return PixelDiff(bool(diff.max() == 0), x.shape, y.shape,
                     float(diff.mean()), int(diff.max()), int(x.shape[0] * x.shape[1]))


def compare_oriented(before: "object", after_data: bytes) -> "PixelDiff":
    """Orientation 을 픽셀에 적용한 '보이는 사진'끼리 비교한다."""
    orientation = before.orientation() if hasattr(before, "orientation") else 1
    base = before.data
    if orientation != 1:
        try:
            base = transpose(base, orientation)
        except Exception:
            pass
    return compare(base, after_data)


def transpose(data: bytes, orientation: int) -> bytes:
    """EXIF Orientation 을 픽셀에 적용해 다시 인코딩한다 (JPEG 품질 95)."""
    from PIL import Image
    img = _pil(data)
    icc = img.info.get("icc_profile")
    method = TRANSPOSE.get(orientation)
    if method:
        const = getattr(getattr(Image, "Transpose", Image), method)
        img = img.transpose(const)
    fmt = "JPEG" if img.format in (None, "JPEG") else img.format
    buf = io.BytesIO()
    params = {}
    if icc:
        params["icc_profile"] = icc
    if fmt == "JPEG":
        img.convert("RGB").save(buf, "JPEG", quality=95, subsampling=0, **params)
    else:
        img.save(buf, fmt, **params)
    return buf.getvalue()
