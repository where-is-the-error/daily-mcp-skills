"""이미지 리더 — 격자 기하·여백·반전·색·알파·디코더 대조."""

from __future__ import annotations

import numpy as np
import pytest
from PIL import Image, ImageDraw

from qr_guard import encoder, reader, render


def test_read_default_image(make_image):
    path = make_image("https://example.com/show", ecc="Q")
    r = reader.read_image(path)
    g = r.geometry
    assert g.found and g.method == "bbox"
    assert g.n_modules == 29 and g.version == 3
    assert g.module_px == pytest.approx(8.0)
    assert g.finder == [1.0, 1.0, 1.0]
    assert g.timing == 1.0
    assert g.quiet_modules == {"left": 4.0, "top": 4.0, "right": 4.0, "bottom": 4.0}
    assert g.cropped == []
    assert g.softness == 0.0
    assert g.rotated_deg == 0.0
    assert g.data_dark_ratio is not None and 0.35 <= g.data_dark_ratio <= 0.65
    assert r.width == r.height == (29 + 8) * 8
    assert r.file_bytes and r.file_bytes > 0
    f = r.format
    assert f.level == "Q" and f.mask is not None
    assert f.dist1 == f.dist2 == 0 and f.copies_agree
    assert f.dark_module is True and f.usage == "format" and f.bch_corrected is False
    assert f.version_info_ok is None
    c = r.contrast
    assert c.ratio == pytest.approx(21.0, abs=0.01)
    assert c.inverted is False and c.dark_rgb == (0, 0, 0) and c.light_rgb == (255, 255, 255)
    assert c.background_from == "quiet-zone" and c.has_alpha is False
    d = r.decode
    assert d.own_ok and d.text == "https://example.com/show" and d.corrected == 0
    assert d.opencv_text == d.text
    assert d.zxing_text == d.text
    assert d.decoders_agree is True


def test_read_without_probe_decoders(make_image):
    path = make_image()
    r = reader.read_image(path, probe_decoders=False)
    assert r.decode.opencv_text is None and r.decode.zxing_text is None and r.decode.zbar_text is None
    assert r.decode.decoders_agree is None
    assert r.decode.own_ok


def test_quiet_zone_zero_is_cropped(make_image):
    path = make_image(border=0)
    r = reader.read_image(path)
    assert r.geometry.found
    assert min(r.geometry.quiet_modules.values()) == 0.0
    assert sorted(r.geometry.cropped) == ["bottom", "left", "right", "top"]
    assert r.decode.own_ok


def test_quiet_zone_partial(make_image):
    path = make_image(border=2)
    r = reader.read_image(path)
    assert r.geometry.quiet_modules["left"] == pytest.approx(2.0, abs=0.01)
    assert r.geometry.cropped == []


def test_inverted_image(make_image):
    path = make_image(dark=(255, 255, 255), light=(12, 12, 12), ecc="Q")
    r = reader.read_image(path)
    assert r.geometry.found
    assert r.contrast.inverted is True
    assert r.contrast.background_from == "quiet-zone"
    assert r.decode.own_ok and r.decode.text == "https://example.com/show"


def test_colored_modules(make_image):
    path = make_image(dark=(200, 30, 30), light=(250, 240, 200))
    r = reader.read_image(path)
    assert r.geometry.found
    assert r.contrast.dark_saturation > 0.35
    assert r.contrast.inverted is False
    assert r.contrast.ratio > 1.0
    assert r.decode.own_ok


def test_transparent_png(make_pil, tmp_path):
    img = make_pil(transparent=True, dark=(0, 0, 0), light=(255, 255, 255))
    path = tmp_path / "alpha.png"
    img.save(path)
    r = reader.read_image(path)
    assert r.geometry.found
    assert r.contrast.has_alpha is True
    assert r.contrast.transparent_background is True
    assert r.decode.own_ok


def test_small_scale_still_reads(make_image):
    path = make_image(scale=2, ecc="H")
    r = reader.read_image(path)
    assert r.geometry.found and r.geometry.module_px == pytest.approx(2.0)
    assert r.decode.own_ok


def test_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        reader.read_image(tmp_path / "nope.png")


def test_blank_image_not_found(tmp_path):
    path = tmp_path / "blank.png"
    Image.new("RGB", (200, 200), (255, 255, 255)).save(path)
    r = reader.read_image(path)
    assert r.geometry.found is False
    assert r.errors and "격자" in r.errors[0]
    assert r.decode.own_ok is False
    assert r.contrast is None and r.format is None


def test_noise_only_image_not_found(tmp_path):
    rng = np.random.default_rng(4)
    arr = rng.integers(0, 256, size=(120, 120, 3), dtype=np.uint8)
    path = tmp_path / "noise.png"
    Image.fromarray(arr).save(path)
    r = reader.read_image(path, probe_decoders=False)
    assert r.geometry.found is False


def test_image_with_caption_noise_below_uses_quad(make_image):
    """A black caption bar below the QR breaks the naive bbox — the quad path takes over."""
    path = make_image(ecc="Q")
    img = Image.open(path).convert("RGB")
    w, h = img.size
    canvas = Image.new("RGB", (w, h + 60), (255, 255, 255))
    canvas.paste(img, (0, 0))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle([20, h + 10, w - 20, h + 45], fill=(0, 0, 0))
    noisy = path.with_name("with-caption.png")
    canvas.save(noisy)
    r = reader.read_image(noisy)
    assert r.geometry.found
    assert r.decode.own_ok and r.decode.text == "https://example.com/show"


def test_rotated_image_if_quad_decoder_present(make_image):
    pytest.importorskip("cv2")
    path = make_image(ecc="H")
    img = Image.open(path).convert("RGB")
    rotated = img.rotate(12, resample=Image.BICUBIC, expand=True, fillcolor=(255, 255, 255))
    p2 = path.with_name("rotated.png")
    rotated.save(p2)
    r = reader.read_image(p2)
    assert r.geometry.found
    assert r.geometry.method in ("opencv-quad", "zxing-quad")
    assert abs(abs(r.geometry.rotated_deg) - 12) < 4
    assert r.decode.own_ok and r.decode.text == "https://example.com/show"


def test_large_version_reads(make_image):
    path = make_image("https://example.com/" + "a" * 120, ecc="Q", scale=4)
    r = reader.read_image(path)
    assert r.geometry.found
    assert r.geometry.version >= 8
    assert r.format.version_info_ok is True
    assert r.decode.own_ok


def test_soft_image_measured(make_image):
    path = make_image(scale=6, ecc="Q")
    img = Image.open(path).convert("RGB")
    from PIL import ImageFilter
    blurred = img.resize((img.width // 2, img.height // 2), Image.BILINEAR)
    blurred = blurred.filter(ImageFilter.GaussianBlur(radius=0.8))
    p2 = path.with_name("soft.png")
    blurred.save(p2)
    r = reader.read_image(p2)
    if r.geometry.found:
        assert r.geometry.softness is not None and r.geometry.softness > 0.0


def test_otsu_bimodal():
    values = np.array([0] * 50 + [255] * 50)
    assert reader.otsu(values) == pytest.approx(128.0)


def test_otsu_empty():
    assert reader.otsu(np.array([])) == 127.5


def test_relative_luminance_and_contrast():
    assert reader.relative_luminance((0, 0, 0)) == 0.0
    assert reader.relative_luminance((255, 255, 255)) == pytest.approx(1.0)
    assert reader.contrast_ratio((0, 0, 0), (255, 255, 255)) == pytest.approx(21.0)
    assert reader.contrast_ratio((128, 128, 128), (128, 128, 128)) == pytest.approx(1.0)


def test_saturation():
    assert reader.saturation((10, 10, 10)) == 0.0
    assert reader.saturation((255, 0, 0)) == 1.0
    assert reader.saturation((255, 128, 128)) == pytest.approx(0.498, abs=0.01)


def test_exif_transpose_applied(tmp_path):
    sym = encoder.encode("https://example.com/exif", ecc="Q")
    img = render.matrix_to_image(sym.matrix, scale=6, border=4)
    exif = Image.Exif()
    exif[274] = 6  # rotate 90 CW on display
    path = tmp_path / "exif.png"
    img.save(path, exif=exif)
    r = reader.read_image(path)
    assert r.geometry.found
    assert r.decode.own_ok and r.decode.text == "https://example.com/exif"


def test_grayscale_input(make_pil, tmp_path):
    img = make_pil().convert("L")
    path = tmp_path / "gray.png"
    img.save(path)
    r = reader.read_image(path)
    assert r.geometry.found and r.decode.own_ok


def test_function_checks_masks_consistent():
    checks = reader.function_checks(7)
    assert checks["n"] == 45
    for mask, _ in checks["finder"]:
        assert mask.sum() == 64  # 7×7 finder + separator ring
    assert checks["alignment"] is not None
