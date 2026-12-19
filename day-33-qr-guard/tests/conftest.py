"""테스트 공용 도구 — 인코더로 만든 이미지와 임시 파일."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from qr_guard import audit as audit_mod  # noqa: E402
from qr_guard import encoder as enc  # noqa: E402
from qr_guard import reader as reader_mod  # noqa: E402
from qr_guard import render  # noqa: E402


@pytest.fixture
def make_image(tmp_path):
    """Payload → PNG 파일 경로 (기본: Q · 8px/모듈 · 여백 4모듈 · 검정/흰색)."""
    counter = {"i": 0}

    def build(payload="https://example.com/show", *, ecc="Q", scale=8, border=4,
              dark=(0, 0, 0), light=(255, 255, 255), transparent=False, mask=None,
              version=None, name=None, suffix=".png"):
        counter["i"] += 1
        symbol = enc.encode(payload, ecc=ecc, mask=mask, version=version)
        img = render.matrix_to_image(symbol.matrix, scale=scale, border=border, dark=dark,
                                     light=light, transparent=transparent)
        path = tmp_path / (name or f"qr-{counter['i']}{suffix}")
        img.save(path)
        return path

    return build


@pytest.fixture
def make_pil():
    def build(payload="https://example.com/show", *, ecc="Q", scale=8, border=4,
              dark=(0, 0, 0), light=(255, 255, 255), transparent=False, mask=None):
        symbol = enc.encode(payload, ecc=ecc, mask=mask)
        return render.matrix_to_image(symbol.matrix, scale=scale, border=border, dark=dark,
                                      light=light, transparent=transparent)

    return build


@pytest.fixture
def audit_fast(monkeypatch):
    """No camera probe — for tests that only need geometry/decode."""
    def run(source):
        return audit_mod.audit_image(source, probe=False)
    return run


@pytest.fixture
def read():
    return reader_mod.read_image
