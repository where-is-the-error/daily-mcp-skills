"""파일에서 사실만 뽑는지 — 화면에서 안 보이는 글자를 진짜로 잡는지."""

from __future__ import annotations

import pymupdf
import pytest

from pdf_guard.inspect import NotAPdf, PasswordRequired, inspect, render_page

from conftest import CLEAN, LEAK, PLANTED, REPORT, SCAN


@pytest.fixture(scope="module")
def facts():
    return inspect(LEAK)


class TestContractLeak:
    def test_pages(self, facts):
        assert facts.page_count == 2
        assert facts.complete is True
        assert facts.pages_inspected == 2

    def test_chars(self, facts):
        assert 170 <= facts.chars <= 185

    def test_hidden_kinds(self, facts):
        assert {item.kind for item in facts.hidden} == {"box", "annot", "white"}

    def test_hidden_all_invisible(self, facts):
        assert all(item.flat for item in facts.hidden)

    def test_hidden_chars(self, facts):
        by_kind = {item.kind: item.chars for item in facts.hidden}
        assert by_kind["box"] == 15
        assert by_kind["annot"] == 18
        assert by_kind["white"] == 16

    def test_secret_kinds(self, facts):
        assert {hit.kind for hit in facts.secrets} == {"rrn", "phone", "email"}

    def test_metadata(self, facts):
        assert facts.metadata["author"] == "홍길동"
        assert "초안" in facts.metadata["title"]

    def test_attachments(self, facts):
        assert facts.attachments == ["memo.txt"]

    def test_off_layer_found(self, facts):
        assert len(facts.ocgs) == 1
        assert facts.ocgs[0]["on"] is False

    def test_not_encrypted(self, facts):
        assert facts.encrypted is False

    def test_no_warnings(self, facts):
        assert facts.warnings == []

    def test_page_shapes_and_annots(self, facts):
        page = facts.page(1)
        assert page.rotation == 0
        assert len(page.annots) == 2
        assert len(page.shapes) >= 3
        assert page.width_mm == pytest.approx(210, abs=0.2)

    def test_scan_page_has_image(self, facts):
        assert facts.page(2).images
        assert facts.page(2).text.strip() == ""


class TestClean:
    def test_hidden_empty(self):
        assert inspect(CLEAN).hidden == []

    def test_secrets_empty(self):
        assert inspect(CLEAN).secrets == []

    def test_metadata_stripped(self):
        facts = inspect(CLEAN)
        assert facts.metadata.get("author", "") == ""

    def test_no_attachments(self):
        assert inspect(CLEAN).attachments == []

    def test_fewer_chars(self):
        assert inspect(CLEAN).chars < inspect(LEAK).chars


class TestReport:
    def test_clean_report(self):
        facts = inspect(REPORT)
        assert facts.page_count == 2
        assert facts.chars == 1618
        assert facts.hidden == []
        assert facts.secrets == []

    def test_page_size_is_a4(self):
        assert inspect(REPORT).page(1).width_mm == pytest.approx(210, abs=0.3)


class TestScanOnly:
    def test_no_text(self):
        facts = inspect(SCAN)
        assert facts.has_text is False
        assert sum(len(page.images) for page in facts.pages) == 2

    def test_low_dpi_image(self):
        facts = inspect(SCAN)
        assert facts.page(1).images[0].dpi < 120


class TestPlanted:
    def test_every_planted_page_has_facts(self):
        facts = inspect(PLANTED)
        assert facts.page_count == 13
        assert facts.chars > 500

    def test_hidden_four_kinds(self):
        kinds = {item.kind for item in inspect(PLANTED).hidden}
        assert kinds == {"box", "annot", "white", "image"}

    def test_widget_found(self):
        assert sum(page.widgets for page in inspect(PLANTED).pages) == 1

    def test_xmp_found(self):
        assert "xmpMM:History" in inspect(PLANTED).xmp


class TestOptions:
    def test_max_pages_truncates(self):
        facts = inspect(PLANTED, max_pages=3)
        assert facts.page_count == 13
        assert facts.pages_inspected == 3
        assert facts.complete is False
        assert "앞 3쪽만" in facts.warnings[0]

    def test_deep_false_skips_render(self):
        facts = inspect(LEAK, deep=False)
        assert facts.hidden == []
        assert {hit.kind for hit in facts.secrets} == {"rrn", "phone", "email"}

    def test_dpi_low_still_finds_box(self):
        facts = inspect(LEAK, dpi=72)
        assert any(item.kind == "box" for item in facts.hidden)


class TestErrors:
    def test_missing(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            inspect(tmp_path / "nope.pdf")

    def test_not_a_pdf(self, tmp_path):
        path = tmp_path / "a.txt"
        path.write_text("그냥 글", encoding="utf-8")
        with pytest.raises(NotAPdf):
            inspect(path)

    def test_broken_pdf(self, tmp_path):
        path = tmp_path / "broken.pdf"
        path.write_bytes(b"%PDF-1.7\nthis is not really a pdf")
        with pytest.raises(NotAPdf):
            inspect(path)

    def test_password(self, tmp_path):
        doc = pymupdf.open()
        doc.new_page().insert_text((72, 72), "secret")
        path = tmp_path / "locked.pdf"
        doc.save(str(path), encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="user")
        doc.close()
        with pytest.raises(PasswordRequired):
            inspect(path)


class TestRender:
    def test_render_page(self, tmp_path):
        path, width, height = render_page(LEAK, 1, dpi=100, out_dir=tmp_path)
        assert path.exists()
        assert path.stat().st_size > 5000
        assert width == pytest.approx(826, abs=2)
        assert height == pytest.approx(1169, abs=2)

    def test_render_page_out_of_range(self, tmp_path):
        with pytest.raises(IndexError):
            render_page(LEAK, 99, out_dir=tmp_path)

    def test_render_does_not_touch_source(self, tmp_path):
        before = LEAK.read_bytes()
        render_page(LEAK, 1, out_dir=tmp_path)
        assert LEAK.read_bytes() == before
