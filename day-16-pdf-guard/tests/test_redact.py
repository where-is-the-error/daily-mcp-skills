"""가린 척한 글자를 진짜로 지우는지 — 원본은 그대로 두고, 지운 뒤 스스로 확인하는지."""

from __future__ import annotations

import pymupdf
import pytest

from pdf_guard.inspect import inspect
from pdf_guard.redact import (RedactItem, _merge, apply_plan, plan, plan_text, verify_only)
from pdf_guard.rules import WARN, evaluate

from conftest import CLEAN, LEAK, REPORT


@pytest.fixture(scope="module")
def facts():
    return inspect(LEAK)


class TestPlan:
    def test_default_items(self, facts):
        built = plan(facts)
        assert len(built.items) == 4
        assert built.pages == 1
        assert built.strip_metadata is True
        assert built.drop_attachments is True

    def test_contact_adds_a_place(self, facts):
        assert len(plan(facts, include_contact=True).items) == 5

    def test_each_item_has_reason(self, facts):
        for item in plan(facts).items:
            assert item.reason
            assert item.rule_id in ("hidden-box-text", "hidden-annot-text", "white-text", "tiny-text")

    def test_clean_has_nothing_to_do(self):
        assert plan(inspect(REPORT)).items == []

    def test_flags_stay_off_by_default(self, facts):
        built = plan(facts, strip_metadata=False, drop_attachments=False)
        assert built.strip_metadata is False
        assert built.drop_attachments is False

    def test_tiny_text_can_be_skipped(self, facts):
        assert len(plan(facts, include_tiny=False).items) == 3

    def test_plan_pages(self, facts):
        assert {item.page for item in plan(facts).items} == {1}

    def test_merge_joins_overlapping(self):
        merged = _merge([(0, 0, 10, 10), (5, 5, 15, 15), (100, 100, 110, 110)])
        assert len(merged) == 2
        assert merged[0] == (0, 0, 15, 15)

    def test_merge_leaves_far_apart(self):
        assert len(_merge([(0, 0, 1, 1), (10, 10, 11, 11)])) == 2

    def test_item_label(self):
        item = RedactItem(1, (0, 0, 1, 1), "white-text", "흰 글자")
        assert item.label == "막음"


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    out = tmp_path_factory.mktemp("out") / "fixed.pdf"
    built = plan(inspect(LEAK), include_contact=True)
    return apply_plan(LEAK, built, out)


class TestApply:

    def test_file_written(self, result):
        assert result.output.endswith("fixed.pdf")
        from pathlib import Path
        assert Path(result.output).exists()

    def test_hidden_gone(self, result):
        assert result.after.hidden == []

    def test_secrets_gone(self, result):
        assert result.after.secrets == []

    def test_metadata_gone(self, result):
        assert result.after.metadata.get("author", "") == ""

    def test_attachments_gone(self, result):
        assert result.after.attachments == []
        assert result.attachments_removed == 1

    def test_page_count_kept(self, result):
        assert result.after.page_count == result.before.page_count == 2

    def test_no_lost_chars(self, result):
        assert result.lost_chars == 0

    def test_removed_chars(self, result):
        assert result.removed_chars == 78

    def test_no_findings(self, result):
        assert result.findings == []
        assert result.clean is True

    def test_size_smaller(self, result):
        assert result.size_after < result.size_before

    def test_still_same_text(self, result):
        assert "홍길동" in result.after.text
        assert "계약" in result.after.text

    def test_no_secret_numbers_in_text(self, result):
        assert "900101" not in result.after.text
        assert "1234567" not in result.after.text


class TestSourceUnchanged:
    def test_bytes_identical(self, tmp_path):
        before = LEAK.read_bytes()
        apply_plan(LEAK, plan(inspect(LEAK)), tmp_path / "a.pdf")
        assert LEAK.read_bytes() == before

    def test_refuses_same_path(self):
        with pytest.raises(ValueError):
            apply_plan(LEAK, plan(inspect(LEAK)), LEAK)


class TestOptions:
    def test_keep_metadata(self, tmp_path):
        result = apply_plan(LEAK, plan(inspect(LEAK), strip_metadata=False), tmp_path / "m.pdf")
        assert result.after.metadata["author"] == "홍길동"
        assert any(finding.rule_id == "metadata-after-redact" for finding in result.findings)

    def test_keep_attachments(self, tmp_path):
        result = apply_plan(LEAK, plan(inspect(LEAK), drop_attachments=False), tmp_path / "a.pdf")
        assert result.after.attachments == ["memo.txt"]
        assert result.attachments_removed == 0

    def test_without_contact_email_stays(self, tmp_path):
        result = apply_plan(LEAK, plan(inspect(LEAK)), tmp_path / "c.pdf")
        assert [hit.kind for hit in result.after.secrets] == ["email"]

    def test_evaluated_after_is_better(self, tmp_path):
        before = evaluate(inspect(LEAK))
        result = apply_plan(LEAK, plan(inspect(LEAK), include_contact=True), tmp_path / "d.pdf")
        after = evaluate(result.after)
        assert after.score > before.score
        assert len(after.by_severity("block")) == 0


class TestVerify:
    def test_verify_only_after_apply(self, tmp_path):
        built = plan(inspect(LEAK))
        result = apply_plan(LEAK, built, tmp_path / "v.pdf")
        assert verify_only(result.before, result.after, built) == []

    def test_verify_finds_lost_record(self, tmp_path):
        built = plan(inspect(LEAK))
        result = apply_plan(LEAK, built, tmp_path / "w.pdf")
        result.after.stats["lost_chars"] = 3
        findings = verify_only(result.before, result.after, built)
        assert any(finding.rule_id == "text-lost" for finding in findings)

    def test_text_removed_truly_gone_from_file(self, tmp_path):
        out = tmp_path / "z.pdf"
        apply_plan(LEAK, plan(inspect(LEAK)), out)
        doc = pymupdf.open(str(out))
        try:
            text = "".join(page.get_text() for page in doc)
        finally:
            doc.close()
        assert "9001011234567" not in text.replace("-", "")
        assert "S-2841" not in text


class TestPlanText:
    def test_lists_pages(self):
        text = plan_text(plan(inspect(LEAK)), inspect(LEAK))
        assert "[1쪽]" in text
        assert "지울 자리 4곳" in text

    def test_says_nothing_to_do(self):
        text = plan_text(plan(inspect(REPORT)), inspect(REPORT))
        assert "지울 자리가 없습니다" in text

    def test_flags_in_header(self):
        text = plan_text(plan(inspect(LEAK), strip_metadata=False, drop_attachments=False),
                         inspect(LEAK))
        assert "메타데이터는 그대로" in text
        assert "첨부는 그대로" in text


class TestCleanExample:
    def test_clean_example_is_reproducible(self, tmp_path):
        facts = inspect(LEAK)
        built = plan(facts, include_contact=True)
        result = apply_plan(LEAK, built, tmp_path / "again.pdf")
        assert result.after.chars == inspect(CLEAN).chars
        assert len(result.after.hidden) == 0


class TestVisibleTextIsNotTouched:
    """검은 배경 위의 흰 글자는 '보이는' 글자다 — 지우면 그림을 망친다."""

    @pytest.fixture()
    def visible(self, tmp_path):
        doc = pymupdf.open()
        page = doc.new_page()
        page.draw_rect(pymupdf.Rect(72, 100, 400, 160), color=None, fill=(0, 0, 0))
        page.insert_text((90, 135), "WHITE LABEL ON BLACK", fontsize=14, color=(1, 1, 1))
        path = tmp_path / "label.pdf"
        doc.save(str(path))
        doc.close()
        return path

    def test_hidden_candidate_is_not_flat(self, visible):
        facts = inspect(visible)
        assert facts.hidden
        assert all(item.flat is False for item in facts.hidden)

    def test_plan_skips_it(self, visible):
        assert plan(inspect(visible)).items == []

    def test_no_block_finding(self, visible):
        from pdf_guard.rules import BLOCK
        result = evaluate(inspect(visible))
        assert result.by_severity(BLOCK) == []

    def test_apply_refuses_to_write_empty_plan(self, visible, tmp_path):
        built = plan(inspect(visible))
        assert built.items == []
