"""보고서 문장 — 숫자를 말로 옮길 때 무엇을 같이 적는지."""

from __future__ import annotations

import pytest

from pdf_guard import report as reportmod
from pdf_guard.inspect import inspect
from pdf_guard.rules import evaluate

from conftest import CLEAN, LEAK, REPORT


@pytest.fixture(scope="module")
def leak_facts():
    return inspect(LEAK)


@pytest.fixture(scope="module")
def leak_report(leak_facts):
    return evaluate(leak_facts)


class TestSummary:
    def test_header(self, leak_facts):
        text = reportmod.summary_text(leak_facts)
        assert text.startswith("contract-leak.pdf")
        assert "2쪽" in text
        assert "글자" in text

    def test_metadata_shown(self, leak_facts):
        text = reportmod.summary_text(leak_facts)
        assert "author=홍길동" in text

    def test_attachments_shown(self, leak_facts):
        assert "첨부 1개: memo.txt" in reportmod.summary_text(leak_facts)

    def test_hidden_count(self, leak_facts):
        assert "덮인 글자 3곳" in reportmod.summary_text(leak_facts)

    def test_secret_kinds(self, leak_facts):
        text = reportmod.summary_text(leak_facts)
        assert "주민등록번호 모양 1건" in text
        assert "900101" not in text

    def test_truncation_warning(self, leak_facts):
        facts = inspect(LEAK, max_pages=1)
        text = reportmod.summary_text(facts)
        assert "앞 1쪽만 봄" in text
        assert "⚠️" in text

    def test_name_of(self, leak_facts):
        assert reportmod.name_of(leak_facts) == "contract-leak.pdf"


class TestReportText:
    def test_score_line(self, leak_report, leak_facts):
        text = reportmod.report_text(leak_report, leak_facts)
        assert "점수 0/100" in text
        assert "판정 보류" in text
        assert "규칙 36종" in text

    def test_block_only(self, leak_report, leak_facts):
        text = reportmod.report_text(leak_report, leak_facts, severity="block")
        assert "[막음]" in text
        assert "[주의]" not in text
        assert "hidden-layer" not in text

    def test_info_includes_all(self, leak_report, leak_facts):
        text = reportmod.report_text(leak_report, leak_facts)
        assert "[막음]" in text and "[주의]" in text and "[참고]" in text

    def test_limits_can_be_hidden(self, leak_report, leak_facts):
        text = reportmod.report_text(leak_report, leak_facts, include_limits=False)
        assert "한계 — 이 도구가 보지 않는 것" not in text

    def test_clean_says_nothing_found(self):
        facts = inspect(REPORT)
        text = reportmod.report_text(evaluate(facts), facts)
        assert "걸린 항목이 없습니다" in text
        assert "규칙들 안에서" in text

    def test_fix_hint_shown(self, leak_report, leak_facts):
        assert "redact_plan" in reportmod.report_text(leak_report, leak_facts)


class TestHidden:
    def test_lists_all(self, leak_facts):
        text = reportmod.hidden_text(leak_facts)
        assert "덮인 글자 후보 3곳" in text
        assert "검은 도형이 덮음" in text
        assert "주석이 덮음" in text
        assert "흰 글자" in text
        assert "화면에서 안 보임" in text

    def test_explains_difference(self, leak_facts):
        assert "가린 것과 지운 것은 다릅니다" in reportmod.hidden_text(leak_facts)

    def test_empty(self):
        assert "찾지 못했습니다" in reportmod.hidden_text(inspect(REPORT))


class TestSecrets:
    def test_masked(self, leak_facts):
        text = reportmod.secrets_text(leak_facts)
        assert "900101-1234567" not in text
        assert "hong@example.com" not in text
        assert "010-1234-5678" not in text
        assert "900••••••••" in text

    def test_counts(self, leak_facts):
        text = reportmod.secrets_text(leak_facts)
        assert "주민등록번호 모양 1건 · 1쪽" in text

    def test_none(self):
        assert "찾지 못했습니다" in reportmod.secrets_text(inspect(CLEAN))


class TestCompare:
    def test_deltas(self, leak_facts):
        clean = inspect(CLEAN)
        text = reportmod.compare_text(leak_facts, evaluate(leak_facts), clean, evaluate(clean))
        assert "전 → 후" in text
        assert "점수 0 → 76" in text
        assert "막음 5 → 0" in text
        assert "덮인 글자 후보 3 → 0곳" in text

    def test_lost_chars_note(self, leak_facts):
        clean = inspect(CLEAN)
        text = reportmod.compare_text(leak_facts, evaluate(leak_facts), clean, evaluate(clean),
                                      lost_chars=4)
        assert "지운 자리 밖에서 4자 사라짐" in text

    def test_remaining_blocks(self, leak_facts):
        clean = inspect(CLEAN)
        text = reportmod.compare_text(clean, evaluate(clean), leak_facts, evaluate(leak_facts))
        assert "아직 남은 막음 항목" in text

    def test_none_left(self, leak_facts):
        clean = inspect(CLEAN)
        text = reportmod.compare_text(leak_facts, evaluate(leak_facts), clean, evaluate(clean))
        assert "남은 막음 항목 0" in text


class TestLimits:
    def test_limits_mention_ocr(self):
        assert "OCR" in reportmod.LIMITS

    def test_limits_mention_authenticity(self):
        assert "모양만 봅니다" in reportmod.LIMITS

    def test_limits_mention_page_cap(self):
        assert "200쪽" in reportmod.LIMITS
