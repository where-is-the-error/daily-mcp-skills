"""SPDX 식 — 읽고, 계열로 나누고, 정책에 맞대어 한 가지로 줄인다."""

from __future__ import annotations

import pytest

from dep_guard import spdx


class TestExpression:
    def test_simple(self):
        expr = spdx.parse_expression("MIT")
        assert expr.kind == "lic"
        assert expr.value == "MIT"

    def test_or(self):
        expr = spdx.parse_expression("MIT OR Apache-2.0")
        assert expr.kind == "or"
        assert expr.licenses() == ["MIT", "Apache-2.0"]

    def test_and(self):
        expr = spdx.parse_expression("MIT AND Apache-2.0")
        assert expr.kind == "and"

    def test_parentheses(self):
        expr = spdx.parse_expression("(MIT OR GPL-3.0-only) AND Apache-2.0")
        assert expr.kind == "and"
        assert "MIT" in expr.licenses()

    def test_with_exception(self):
        expr = spdx.parse_expression("GPL-2.0-only WITH Classpath-exception-2.0")
        assert expr.kind == "with"
        assert expr.value == "Classpath-exception-2.0"

    def test_license_ref(self):
        expr = spdx.parse_expression("LicenseRef-Acme-Internal")
        assert expr.value == "LicenseRef-Acme-Internal"

    def test_empty_raises(self):
        with pytest.raises(spdx.ParseError):
            spdx.parse_expression("")

    def test_unbalanced_raises(self):
        with pytest.raises(spdx.ParseError):
            spdx.parse_expression("(MIT OR Apache-2.0")

    def test_dangling_operator_raises(self):
        with pytest.raises(spdx.ParseError):
            spdx.parse_expression("MIT AND")

    def test_text_roundtrip(self):
        expr = spdx.parse_expression("MIT OR Apache-2.0")
        assert "OR" in expr.text()

    def test_noassertion_not_an_expression(self):
        with pytest.raises(spdx.ParseError):
            spdx.parse_expression("NOASSERTION")


class TestFamily:
    @pytest.mark.parametrize("ident,family", [
        ("MIT", spdx.PERMISSIVE),
        ("Apache-2.0", spdx.PERMISSIVE),
        ("BSD-3-Clause", spdx.PERMISSIVE),
        ("ISC", spdx.PERMISSIVE),
        ("0BSD", spdx.PUBLIC_DOMAIN),
        ("MPL-common-error", spdx.UNKNOWN),
        ("MPL-2.0", spdx.WEAK),
        ("LGPL-3.0-only", spdx.WEAK),
        ("GPL-2.0-only", spdx.STRONG),
        ("AGPL-3.0-only", spdx.NETWORK),
        ("SSPL-1.0", spdx.SOURCE_AVAILABLE),
        ("BUSL-1.1", spdx.SOURCE_AVAILABLE),
        ("UNLICENSED", spdx.PROPRIETARY),
        ("LicenseRef-Custom", spdx.UNKNOWN),
    ])
    def test_family(self, ident, family):
        assert spdx.family_of(ident) == family

    def test_case_insensitive(self):
        assert spdx.family_of("mit") == spdx.PERMISSIVE

    def test_unknown_for_junk(self):
        assert spdx.family_of("Totally-Made-Up") == spdx.UNKNOWN


class TestFreeText:
    @pytest.mark.parametrize("text,expected", [
        ("MIT License", "MIT"),
        ("The MIT License (MIT)", "MIT"),
        ("Apache Software License", "Apache-2.0"),
        ("Apache License 2.0", "Apache-2.0"),
        ("BSD License", "BSD-3-Clause"),
        ("BSD 2-Clause License", "BSD-2-Clause"),
        ("ISC License", "ISC"),
        ("Mozilla Public License 2.0", "MPL-2.0"),
        ("GNU General Public License v3", "GPL-3.0-only"),
        ("GNU Affero General Public License v3", "AGPL-3.0-only"),
        ("Python Software Foundation License", "PSF-2.0"),
        ("The Unlicense", "Unlicense"),
        ("", None),
        ("SEE LICENSE IN LICENSE.txt", None),
        ("UNKNOWN", None),
        ("Completely invented terms", None),
    ])
    def test_mapping(self, text, expected):
        assert spdx.from_free_text(text) == expected

    def test_normalization_note_only_when_changed(self):
        assert spdx.normalization_note("MIT License") == "MIT"
        assert spdx.normalization_note("MIT") == ""


class TestEvaluate:
    def test_permissive_ok(self):
        verdict = spdx.evaluate("MIT")
        assert verdict.status == "ok"

    def test_agpl_blocks(self):
        verdict = spdx.evaluate("AGPL-3.0-only")
        assert verdict.status == "block"

    def test_sspl_blocks(self):
        assert spdx.evaluate("SSPL-1.0").status == "block"

    def test_gpl_warns(self):
        assert spdx.evaluate("GPL-3.0-only").status == "warn"

    def test_lgpl_warns(self):
        assert spdx.evaluate("LGPL-2.1-only").status == "warn"

    def test_or_picks_best_branch(self):
        verdict = spdx.evaluate("MIT OR GPL-3.0-only")
        assert verdict.status == "ok"
        assert verdict.chosen == "MIT"

    def test_and_takes_worst(self):
        verdict = spdx.evaluate("MIT AND AGPL-3.0-only")
        assert verdict.status == "block"

    def test_and_records_alternative(self):
        verdict = spdx.evaluate("MIT AND GPL-3.0-only")
        assert verdict.status == "warn"

    def test_with_downgrades_to_warn(self):
        assert spdx.evaluate("GPL-2.0-only WITH Classpath-exception-2.0").status == "warn"

    def test_unknown_warns(self):
        assert spdx.evaluate("LicenseRef-Weird").status == "warn"

    def test_empty_blocks(self):
        verdict = spdx.evaluate("")
        assert verdict.status == "block"
        assert verdict.error

    def test_unparsable_warns(self):
        verdict = spdx.evaluate("MIT OR")
        assert verdict.status == "warn"
        assert verdict.error

    def test_deprecated_flagged(self):
        verdict = spdx.evaluate("GPL-3.0")
        assert verdict.deprecated == ["GPL-3.0"]

    def test_alternatives_listed(self):
        verdict = spdx.evaluate("MIT OR Apache-2.0")
        assert any("Apache-2.0" in item for item in verdict.alternatives)

    def test_families_text(self):
        assert "허용형" in spdx.families_text(spdx.evaluate("MIT"))


class TestPolicy:
    def test_default_allows_mit(self):
        assert spdx.Policy().status_of("MIT") == "ok"

    def test_default_blocks_agpl(self):
        assert spdx.Policy().status_of("AGPL-3.0-only") == "block"

    def test_explicit_allow_wins(self):
        policy = spdx.Policy(allow_ids=("GPL-3.0-only",))
        assert policy.status_of("GPL-3.0-only") == "ok"

    def test_explicit_block_wins_over_family(self):
        policy = spdx.Policy(block_ids=("MIT",))
        assert policy.status_of("MIT") == "block"

    def test_unknown_is_warn(self):
        assert spdx.Policy().status_of("Something-Else") == "warn"

    def test_describe(self):
        assert spdx.describe(spdx.evaluate("MIT")) == "MIT"
