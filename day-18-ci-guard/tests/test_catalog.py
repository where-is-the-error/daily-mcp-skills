"""규칙 목록 자체의 품질 — 빈 설명·중복 id·모르는 영역이 없는지."""

from __future__ import annotations

import pytest

from ci_guard import perms, rules
from ci_guard.report import SEV_LABEL, SEV_MARK


class TestCatalogShape:
    def test_ids_unique(self):
        ids = [rule.id for rule in rules.CATALOG]
        assert len(ids) == len(set(ids))

    def test_by_id_matches(self):
        assert set(rules.BY_ID) == {rule.id for rule in rules.CATALOG}
        assert len(rules.BY_ID) == len(rules.CATALOG)

    def test_every_rule_has_text(self):
        for rule in rules.CATALOG:
            assert rule.title.strip(), rule.id
            assert len(rule.lesson) > 20, rule.id
            assert rule.fine_when.strip(), rule.id
            assert rule.fix.strip(), rule.id

    def test_domains_are_known(self):
        for rule in rules.CATALOG:
            assert rule.domain in rules.DOMAINS, rule.id

    def test_severities_are_valid(self):
        for rule in rules.CATALOG:
            assert rule.severity in rules.SEVERITY_WEIGHT, rule.id

    def test_every_domain_has_a_rule(self):
        used = {rule.domain for rule in rules.CATALOG}
        assert used == set(rules.DOMAINS)

    def test_every_domain_has_a_description(self):
        for domain, text in rules.DOMAINS.items():
            assert text.strip(), domain

    def test_severity_labels_cover_all(self):
        for severity in rules.SEVERITY_WEIGHT:
            assert severity in SEV_LABEL
            assert severity in SEV_MARK

    def test_catalog_rows(self):
        rows = rules.catalog_rows()
        assert len(rows) == len(rules.CATALOG)
        assert set(rows[0]) == {"id", "domain", "severity", "title", "lesson", "fine_when", "fix"}

    def test_weight_positive(self):
        for rule in rules.CATALOG:
            assert rule.weight > 0


class TestWeightsOrder:
    def test_block_heavier_than_warn_heavier_than_info(self):
        assert rules.SEVERITY_WEIGHT["block"] > rules.SEVERITY_WEIGHT["warn"] > rules.SEVERITY_WEIGHT["info"]

    def test_order_matches_severity(self):
        assert rules.SEVERITY_ORDER == {"block": 0, "warn": 1, "info": 2}


class TestPermissions:
    def test_known_scopes(self):
        assert "contents" in perms.SCOPES
        assert "id-token" in perms.SCOPES

    def test_unknown_scope(self):
        assert perms.unknown_scopes({"contnets": "read", "contents": "read"}) == ["contnets"]

    def test_invalid_value(self):
        assert perms.invalid_values({"contents": "rw"}) == [("contents", "rw")]

    def test_expression_value_skipped(self):
        assert perms.invalid_values({"contents": "${{ inputs.x }}"}) == []

    def test_unknown_scope_value_not_double_reported(self):
        assert perms.invalid_values({"contnets": "rw"}) == []

    def test_has_write(self):
        assert perms.has_write({"contents": "write"}, "contents")
        assert perms.has_write("write-all", "contents")
        assert not perms.has_write({"contents": "read"}, "contents")

    def test_describe(self):
        assert perms.describe(None).startswith("없음")
        assert perms.describe("write-all") == "write-all"
        assert "contents: read" in perms.describe({"contents": "read"})

    def test_normalize(self):
        assert perms.normalize({"contents": "read"}) == {"contents": "read"}
        assert perms.normalize("write-all") == {}
