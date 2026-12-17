"""예제 — 저장소에 들어 있는 before/after 가 말한 대로인가(0 → 100)."""

from __future__ import annotations

from pathlib import Path

import pytest

from font_guard import fix as fix_mod
from font_guard.audit import audit_site
from font_guard.face import Face
from font_guard.site import Site

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def audit_of(folder: str):
    base = EXAMPLES / folder
    site = Site.load(base / "fonts.css", html_path=base / "index.html")
    return audit_site(site)


def test_before_is_blocked():
    audit = audit_of("before")
    assert audit.score == 0
    assert audit.verdict == "hold"
    assert audit.counts["block"] >= 5
    hits = set(audit.rules_hit())
    assert {"cov-missing-text", "wt-css-vs-face", "lic-no-embedding", "gly-empty-glyph"} <= hits


def test_after_passes():
    audit = audit_of("after")
    assert audit.score == 100
    assert audit.verdict == "pass"
    assert audit.counts["block"] == 0
    assert audit.counts["warn"] == 0
    assert audit.coverage() == 1.0


def test_before_after_same_text():
    before = audit_of("before")
    after = audit_of("after")
    assert before.site.profile.codepoints == after.site.profile.codepoints
    assert before.site.primary_family() == after.site.primary_family()


def test_examples_ship_no_real_fonts():
    """합성 폰트만 들어 있다 — 실제 폰트 바이너리를 저장소에 넣지 않는다."""
    for path in EXAMPLES.rglob("*"):
        if path.suffix in (".ttf", ".otf", ".woff", ".woff2"):
            assert path.stat().st_size < 200_000, path
            face = Face.load(path)
            assert "Sample font" in (face.names.text(13) or ""), path


def test_before_font_really_misses_chars():
    face = Face.load(EXAMPLES / "before" / "fonts" / "hanul-sans-500.ttf")
    missing = [ch for ch in "가격 ₩12,000 · 배송 →" if ch != " " and not face.covers(ord(ch))]
    assert missing


def test_after_font_covers_text():
    face = Face.load(EXAMPLES / "after" / "fonts" / "hanul-sans-400.woff2")
    html = (EXAMPLES / "after" / "index.html").read_text(encoding="utf-8")
    from font_guard import text as text_mod
    profile = text_mod.profile_text(text_mod.extract_html_text(html))
    assert [code for code in profile.codepoints if not face.covers(code)] == []


def test_fix_on_before_keeps_font_problems(tmp_path):
    base = EXAMPLES / "before"
    site = Site.load(base / "fonts.css", html_path=base / "index.html")
    before = audit_site(site)
    out = tmp_path / "fixed.css"
    text, changes = fix_mod.build_css(site)
    out.write_text(text, encoding="utf-8")
    after = audit_site(Site.load(out, html_path=base / "index.html", base_dir=base))
    fixed = set(before.rules_hit()) - set(after.rules_hit())
    assert {"css-display-block", "css-src-no-format", "wt-css-vs-face"} & fixed or changes
    assert "cov-missing-text" in after.rules_hit()      # 글자 문제는 CSS 로 안 고쳐진다
    assert "lic-no-embedding" in after.rules_hit()
