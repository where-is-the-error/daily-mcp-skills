"""자료 구조와 세는 도구 — 재는 쪽이 틀리면 판정도 틀린다."""

from __future__ import annotations

import pytest

from pdf_guard.model import (Annot, Char, DocFacts, HiddenText, ImageRef, PageFacts, Shape,
                             center_in, color_rgb, mask, mm, rect_area, rect_contains_rect,
                             rect_intersection, union)


def char(text: str = "가", bbox=(10, 20, 22, 32), size: float = 10, color: int = 0) -> Char:
    return Char(1, text, bbox, size, color, "F0", 1)


class TestChar:
    def test_center(self):
        assert char().center == (16, 26)

    @pytest.mark.parametrize("color,white", [
        (0xFFFFFF, True), (0xFAFAFA, True), (0x000000, False), (0xF0F0F0, False),
    ])
    def test_white(self, color, white):
        assert char(color=color).white is white

    def test_frozen(self):
        with pytest.raises(Exception):
            char().size = 3  # type: ignore[misc]


class TestShape:
    def test_fill_luma_black(self):
        assert Shape(1, (0, 0, 10, 10), (0, 0, 0), None, "f", 1).fill_luma == 0

    def test_fill_luma_white(self):
        assert Shape(1, (0, 0, 10, 10), (1, 1, 1), None, "f", 1).fill_luma == pytest.approx(1.0)

    def test_no_fill_is_light(self):
        assert Shape(1, (0, 0, 10, 10), None, (0, 0, 0), "s", 1).fill_luma == 1.0

    def test_area(self):
        assert Shape(1, (5, 5, 15, 25), (0, 0, 0), None, "f", 1).area == 200


class TestAnnot:
    def test_dark_when_black(self):
        assert Annot(1, "Square", (0, 0, 10, 10), (0, 0, 0), (0, 0, 0)).dark is True

    def test_light_when_yellow(self):
        assert Annot(1, "Highlight", (0, 0, 10, 10), None, (1, 1, 0)).dark is False


class TestImage:
    def test_dpi(self):
        image = ImageRef(1, (0, 0, 72, 72), 100, 100, 5)
        assert image.dpi == pytest.approx(100.0)

    def test_dpi_zero_width(self):
        assert ImageRef(1, (0, 0, 0, 72), 0, 100, 5).dpi == 0.0


class TestPageFacts:
    def test_lines_grouped_in_order(self):
        page = PageFacts(1, 595.28, 841.89, 0, [
            Char(1, "나", (0, 0, 6, 10), 10, 0, "F0", 2),
            Char(1, "가", (0, 0, 6, 10), 10, 0, "F0", 1),
        ])
        assert page.text == "가\n나"

    def test_mm(self):
        page = PageFacts(1, 595.28, 841.89, 0)
        assert page.width_mm == pytest.approx(210, abs=0.2)
        assert page.height_mm == pytest.approx(297, abs=0.2)

    def test_area(self):
        assert PageFacts(1, 10, 20, 0).area == 200

    def test_empty_text(self):
        assert PageFacts(1, 10, 20, 0).text == ""


class TestDocFacts:
    def facts(self, pages):
        return DocFacts("a.pdf", 1024, "PDF 1.7", len(pages), len(pages), {}, "", False, -4, [],
                        [], pages)

    def test_chars_and_text(self):
        page = PageFacts(1, 10, 20, 0, [char("가"), char("나")])
        facts = self.facts([page])
        assert facts.chars == 2
        assert facts.text == "가나"

    def test_has_text(self):
        assert self.facts([PageFacts(1, 10, 20, 0)]).has_text is False

    def test_complete(self):
        facts = self.facts([PageFacts(1, 10, 20, 0)])
        assert facts.complete is True
        facts.pages_inspected = 0
        assert facts.complete is False

    def test_page_lookup(self):
        facts = self.facts([PageFacts(1, 10, 20, 0), PageFacts(2, 10, 20, 0)])
        assert facts.page(2).number == 2
        assert facts.page(3) is None


class TestHidden:
    def test_visible_when_flat(self):
        assert HiddenText("box", 1, (0, 0, 1, 1), 3, "샘", True, 0.2, 0.0).visible is False

    def test_visible_when_not_flat(self):
        assert HiddenText("box", 1, (0, 0, 1, 1), 3, "샘", False, 9.0, 120.0).visible is True


class TestRectTools:
    def test_area(self):
        assert rect_area((0, 0, 10, 4)) == 40

    def test_area_negative_is_zero(self):
        assert rect_area((10, 0, 0, 4)) == 0

    def test_contains(self):
        assert rect_contains_rect((0, 0, 10, 10), (2, 2, 8, 8))
        assert not rect_contains_rect((0, 0, 10, 10), (2, 2, 12, 8))

    def test_contains_margin(self):
        assert not rect_contains_rect((0, 0, 10, 10), (1, 1, 9, 9), margin=2)
        assert rect_contains_rect((0, 0, 10, 10), (3, 3, 7, 7), margin=2)

    def test_intersection(self):
        assert rect_intersection((0, 0, 10, 10), (5, 5, 20, 20)) == (5, 5, 10, 10)

    def test_no_intersection(self):
        assert rect_intersection((0, 0, 4, 4), (5, 5, 9, 9)) is None

    def test_union(self):
        assert union([(0, 0, 2, 2), (5, 5, 7, 9)]) == (0, 0, 7, 9)

    def test_color_rgb(self):
        assert color_rgb(0x112233) == (0x11, 0x22, 0x33)

    def test_center_in(self):
        assert center_in((0, 0, 30, 30), char(bbox=(10, 10, 20, 20)))
        assert not center_in((0, 0, 5, 5), char(bbox=(10, 10, 20, 20)))

    def test_center_in_half_point_slack(self):
        assert center_in((0, 0, 15.6, 30), char(bbox=(10, 10, 20, 20)))

    def test_mm(self):
        assert mm(72) == pytest.approx(25.4)


class TestMask:
    def test_keeps_prefix(self):
        assert mask("900101-1234567", keep=3) == "900" + "•" * 8

    def test_short_value_all_dots(self):
        assert mask("12", keep=3) == "••"

    def test_collapses_whitespace(self):
        assert mask("  hong  @x  ", keep=4).startswith("hong")
