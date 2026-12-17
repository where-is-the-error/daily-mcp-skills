"""고치기 — CSS 로 고칠 것과 파일을 바꿔야 할 것을 나누고, 쓴 CSS 를 다시 읽어 잰다."""

from __future__ import annotations

import pytest

from conftest import LATIN_TEXT, make_font
from font_guard import fix as fix_mod
from font_guard.audit import audit_site
from font_guard.bundle import Workspace
from helpers import build

BROKEN_CSS = """/* 한울 상점 */
@font-face {
  font-family: 'T';
  src: url('fonts/a.woff') format('woff'), url('fonts/a.woff2') format('woff2');
  font-weight: 500;
  unicode-range: U+AC00-D7A3;
}
@font-face {
  font-family: 'T';
  src: url('fonts/a.ttf') format('truetype');
  font-weight: 400;
  font-display: block;
}
@font-face {
  font-family: 'T';
  src: url('fonts/a.ttf') format('truetype');
  font-weight: 400;
  font-display: block;
}
body { font-family: 'T'; }
"""


@pytest.fixture()
def workspace(tmp_path):
    woff = make_font(tmp_path / "a.woff", text=LATIN_TEXT, flavor="woff")
    ttf = make_font(tmp_path / "a.ttf", text=LATIN_TEXT)
    woff2 = make_font(tmp_path / "a.woff2", text=LATIN_TEXT, flavor="woff2")
    build(tmp_path, BROKEN_CSS,
          fonts={"fonts/a.woff": woff, "fonts/a.ttf": ttf, "fonts/a.woff2": woff2},
          text="The quick 0123")
    work = Workspace()
    work.open_site(str(tmp_path / "fonts.css"), text="The quick 0123")
    return work


def test_plan_separates_css_and_font(workspace):
    text = workspace.plan_text()
    assert "CSS" in text
    steps = fix_mod.plan(workspace.needs_audit())
    kinds = {step.how for step in steps}
    assert "css" in kinds
    assert kinds <= {"css", "html", "font", "content", "license"}


def test_plan_groups_subjects(workspace):
    steps = fix_mod.plan(workspace.needs_audit())
    for step in steps:
        assert step.subjects
        assert step.line().startswith(f"[{step.rule}]")


def test_classify():
    assert fix_mod.classify("css-no-display") == "css"
    assert fix_mod.classify("cov-missing-text") == "font"
    assert fix_mod.classify("css-no-preload") == "html"
    assert fix_mod.classify("cov-hangul-partial") == "content"
    assert fix_mod.classify("lic-no-embedding") == "font"


def test_write_fixed_css_changes_and_reaudit(workspace):
    record = workspace.write_fixed(str(workspace.site.base_dir / "fixed.css"))
    assert record["path"].endswith("fixed.css")
    comparison = record["comparison"]
    assert comparison["after_score"] >= comparison["before_score"]
    assert comparison["fixed"]
    assert "css-display-block" not in comparison["remaining"]
    assert "wt-css-vs-face" not in comparison["remaining"]
    text = (workspace.site.base_dir / "fixed.css").read_text()
    assert "font-display: swap" in text
    assert "format('woff2')" in text
    assert "unicode-range" not in text or "U+AC00" in text


def test_fixed_css_drops_duplicate_and_orders_woff2_first(workspace):
    record = workspace.write_fixed(str(workspace.site.base_dir / "fixed.css"))
    text = (workspace.site.base_dir / "fixed.css").read_text()
    assert text.count("@font-face") == 2          # 중복 하나 제거
    first_src = text.split("src:")[1]
    assert "format('woff2')" in first_src.split(";")[0]
    assert any("중복" in change for change in record["changes"])


def test_fixed_css_adds_fallback(workspace):
    workspace.write_fixed(str(workspace.site.base_dir / "fixed.css"))
    text = (workspace.site.base_dir / "fixed.css").read_text()
    assert "system-ui" in text
    assert "font-family: 'T', system-ui" in text


def test_refuses_to_overwrite_original(workspace):
    with pytest.raises(ValueError) as exc:
        workspace.write_fixed(str(workspace.site.css.path))
    assert "덮어쓸 수 없습니다" in str(exc.value)


def test_required_chars_file(workspace):
    path = workspace.write_required(str(workspace.site.base_dir / "chars.txt"))
    text = open(path, encoding="utf-8").read()
    assert text.startswith("#")
    assert "T" in text


def test_keep_unicode_range_extended(workspace):
    """unicode-range 가 있었으면 없애지 않고, 실제 덮는 글자까지 넓힌다."""
    workspace.write_fixed(str(workspace.site.base_dir / "fixed.css"))
    text = (workspace.site.base_dir / "fixed.css").read_text()
    assert "unicode-range" in text
    assert "U+AC00-D7A3" in text
    ranges = [line for line in text.splitlines() if "unicode-range" in line][0]
    assert ranges.count("U+") >= 2


def test_build_css_skips_unusable_face(tmp_path):
    font = make_font(tmp_path / "a.ttf", text=LATIN_TEXT)
    css = ("@font-face { font-family: 'T'; src: url('fonts/a.eot') format('embedded-opentype'); "
           "font-weight: 400; }\n"
           "@font-face { font-family: 'T'; src: url('fonts/a.ttf'); font-weight: 400; }\n"
           "body { font-family: 'T'; }\n")
    site = build(tmp_path, css, fonts={"fonts/a.ttf": font}, text="The")
    text, changes = fix_mod.build_css(site)
    assert text.count("@font-face") == 1
    assert any("쓸 수 있는 src" in change for change in changes)


def test_compare_text(tmp_path):
    font = make_font(tmp_path / "a.woff2", text=LATIN_TEXT, flavor="woff2")
    before = ("@font-face { font-family: 'T'; src: url('fonts/a.woff2'); font-weight: 400; }\n"
              "body { font-family: 'T'; }\n")
    after = ("@font-face { font-family: 'T'; font-weight: 400; font-display: swap; "
             "src: url('fonts/a.woff2') format('woff2'); }\n"
             "body { font-family: 'T', system-ui, sans-serif; }\n")
    build(tmp_path, before, fonts={"fonts/a.woff2": font}, text="The")
    (tmp_path / "after.css").write_text(after, encoding="utf-8")
    work = Workspace()
    work.open_site(str(tmp_path / "fonts.css"))
    text = work.compare_text(str(tmp_path / "after.css"))
    assert "→" in text
    assert "사라진 규칙" in text or "남은 규칙" in text
