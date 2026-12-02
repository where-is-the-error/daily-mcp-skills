"""값이 아니라 '모양'을 본다 — 날짜를 계좌번호로 세지 않는지까지."""

from __future__ import annotations

import pytest

from pdf_guard.model import SecretHit
from pdf_guard.secrets import DATE_LIKE, ORDER, find_secrets

from conftest import line_facts


def kinds(text: str) -> dict[str, int]:
    return {hit.kind: hit.count for hit in find_secrets(line_facts(text))}


class TestKinds:
    def test_rrn(self):
        assert kinds("주민등록번호: 900101-1234567") == {"rrn": 1}

    def test_rrn_spaced(self):
        assert kinds("900101 1234567") == {"rrn": 1}

    def test_card(self):
        assert kinds("카드 1234-5678-9012-3456") == {"card": 1}

    def test_card_no_dash(self):
        assert kinds("1234 5678 9012 3456") == {"card": 1}

    def test_passport(self):
        assert kinds("여권 M12345678") == {"passport": 1}

    @pytest.mark.parametrize("number", ["010-1234-5678", "01012345678", "02-123-4567",
                                        "031-1234-5678", "051-123-4567"])
    def test_phone(self, number):
        assert kinds(f"연락처 {number}") == {"phone": 1}

    def test_email(self):
        assert kinds("메일 hong@example.com") == {"email": 1}

    def test_account(self):
        assert kinds("입금 123-456-789012") == {"account": 1}

    def test_nothing(self):
        assert kinds("이번 달 매출은 2,400,000원입니다") == {}

    def test_rrn_wins_over_others(self):
        found = kinds("900101-1234567")
        assert found == {"rrn": 1}


class TestDates:
    @pytest.mark.parametrize("text", [
        "계약 기간: 2026-01-01 ~ 2026-12-31",
        "2026.01.01 부터",
        "2025/12/09 서명",
        "26-01-01",
    ])
    def test_date_is_not_account(self, text):
        assert "account" not in kinds(text)

    def test_date_like_matches(self):
        assert DATE_LIKE.fullmatch("2026-01-01")
        assert DATE_LIKE.fullmatch("26.1.1")
        assert not DATE_LIKE.fullmatch("123-456-789012")

    def test_date_and_account_together(self):
        found = kinds("계약일 2026-01-01 · 계좌 123-456-789012")
        assert found == {"account": 1}


class TestHits:
    def test_count_and_rects(self):
        hits = find_secrets(line_facts("010-1234-5678 그리고 010-9999-8888"))
        assert len(hits) == 1
        assert hits[0].count == 2
        assert len(hits[0].rects) == 2

    def test_sample_is_masked(self):
        hits = find_secrets(line_facts("900101-1234567"))
        assert hits[0].sample.startswith("900")
        assert "1234567" not in hits[0].sample
        assert "•" in hits[0].sample

    def test_page_number_kept(self):
        hits = find_secrets(line_facts("hong@example.com", page=7))
        assert hits[0].page == 7

    def test_empty_line_ignored(self):
        assert find_secrets(line_facts("   ")) == []

    def test_no_chars_means_no_rects(self):
        # 글자는 있는데 bbox 가 비어 있는 경우는 없다 — 대신 매치가 0건인 줄
        assert find_secrets(line_facts("아무 숫자도 없는 줄")) == []

    def test_order_is_fixed(self):
        assert ORDER[0] == "rrn"
        assert set(ORDER) == {"rrn", "card", "passport", "phone", "email", "account"}

    def test_hit_is_frozen(self):
        hit = SecretHit("rrn", 1, 1, "900•••")
        with pytest.raises(Exception):
            hit.count = 2  # type: ignore[misc]
