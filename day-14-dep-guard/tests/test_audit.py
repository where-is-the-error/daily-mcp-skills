"""판정·점수·다음 버전 — 여러 규칙을 하나의 결정으로 줄이는 부분."""

from __future__ import annotations

import pytest

from conftest import TODAY, adv, dep, manifest, pkg, ver
from dep_guard import audit, spdx
from dep_guard.models import Dependency


class TestScoring:
    def test_clean_dependency_passes(self, store):
        store.save(pkg(versions=[ver("1.0.0", maintainers=3)]))
        result = audit.audit(manifest([dep(spec="1.0.0")], lock=True), store)
        assert result.verdict == "통과"
        assert result.score == 100

    def test_blocking_problem_blocks(self, store):
        meta = pkg(versions=[ver("1.0.0", advisories=[adv(severity="CRITICAL")])])
        store.save(meta)
        result = audit.audit(manifest([dep()]), store)
        assert result.verdict == "막음"

    def test_warning_holds(self, store):
        meta = pkg(versions=[ver("1.0.0", deprecated="old")])
        store.save(meta)
        result = audit.audit(manifest([dep()]), store)
        assert result.verdict == "보류"

    def test_score_drops_with_problems(self, store):
        meta = pkg(versions=[ver("1.0.0", advisories=[adv(severity="HIGH")])])
        store.save(meta)
        result = audit.audit(manifest([dep()]), store)
        assert result.score < 100

    def test_score_never_below_zero(self, store):
        meta = pkg(name="lodahs", versions=[ver("1.0.0", license="", yanked=True,
                                                advisories=[adv(severity="CRITICAL", malware=True)])])
        store.save(meta)
        result = audit.audit(manifest([dep(name="lodahs")]), store)
        assert 0 <= result.score <= 100

    def test_missing_snapshot_blocks(self, store):
        result = audit.audit(manifest([dep(name="nowhere")]), store)
        assert result.verdict == "막음"
        assert "nowhere" in result.missing

    def test_counts(self, store):
        meta = pkg(versions=[ver("1.0.0", advisories=[adv(severity="HIGH")])])
        store.save(meta)
        result = audit.audit(manifest([dep()]), store)
        assert result.count("block") >= 1

    def test_project_level_rule_kept_once(self, store):
        meta = pkg(versions=[ver("1.0.0")])
        store.save(meta)
        result = audit.audit(manifest([dep(), dep(name="widget2")]), store)
        occurrences = [item for item in result.findings if item.rule == "missing-lockfile"]
        assert len(occurrences) == 1

    def test_policy_override_accepts_gpl(self, store):
        meta = pkg(versions=[ver("1.0.0", license="GPL-3.0-only")])
        store.save(meta)
        default = audit.audit(manifest([dep()]), store)
        allowed = audit.audit(manifest([dep()]), store, spdx.Policy(allow_ids=("GPL-3.0-only",)))
        assert default.count("warn") > allowed.count("warn")

    def test_checked_at_present(self, store):
        result = audit.audit(manifest([dep()]), store)
        assert result.checked_at

    def test_empty_manifest(self, store):
        result = audit.audit(manifest([]), store)
        assert result.reports == []
        assert result.score == 0


class TestDepReport:
    def test_applicable_rule_count(self, store):
        report = audit.check_dependency(dep(), pkg())
        assert report.evaluated > 10

    def test_not_applicable_rules_not_counted(self, store):
        npm_report = audit.check_dependency(dep(ecosystem="npm"), pkg())
        pypi_report = audit.check_dependency(dep(ecosystem="pypi"), pkg(ecosystem="pypi"))
        # npm 전용 규칙(관리자 수·다운로드)은 PyPI 에서 세지 않는다
        assert npm_report.evaluated != pypi_report.evaluated

    def test_verdict_helper(self):
        assert audit.verdict_of([]) == "통과"

    def test_finding_line_has_severity_label(self):
        from dep_guard.audit import Finding

        finding = Finding("r", "block", "보안", "x", "1.0", "메시지")
        assert "[막음]" in finding.line()


class TestResolution:
    def test_resolves_range(self, store):
        store.save(pkg(versions=[ver("1.0.0"), ver("1.4.0"), ver("2.0.0")]))
        result = audit.audit(manifest([dep(spec="^1.0.0")]), store)
        assert result.reports[0].resolution.resolved == "1.4.0"

    def test_exact_missing(self, store):
        store.save(pkg(versions=[ver("1.0.0")]))
        result = audit.audit(manifest([dep(spec="2.0.0")]), store)
        assert result.reports[0].resolution.resolved is None
        assert "없습니다" in result.reports[0].resolution.reason

    def test_latest_recorded(self, store):
        store.save(pkg(versions=[ver("1.0.0"), ver("2.0.0")]))
        result = audit.audit(manifest([dep(spec="1.0.0")]), store)
        assert result.reports[0].resolution.latest == "2.0.0"

    def test_outdated_major_gap(self, store):
        store.save(pkg(versions=[ver("1.0.0"), ver("4.0.0")]))
        result = audit.audit(manifest([dep(spec="1.0.0")]), store)
        assert result.reports[0].resolution.outdated_major == 3

    def test_pypi_normalized_version(self, store):
        store.save(pkg(ecosystem="pypi", versions=[ver("2.2")]))
        result = audit.audit(manifest([dep(spec="==2.2.0", ecosystem="pypi")], ecosystem="pypi"), store)
        assert result.reports[0].resolution.resolved == "2.2"


class TestUpgradePath:
    def test_finds_next_safe(self):
        meta = pkg(versions=[
            ver("1.0.0"),
            ver("1.1.0", advisories=[adv(fixed="1.2.0")]),
            ver("1.2.0"),
            ver("2.0.0"),
        ])
        same, major = audit.upgrade_path(meta, "1.0.0")
        assert [step.version for step in same] == ["1.2.0"]

    def test_skips_deprecated(self):
        meta = pkg(versions=[ver("1.0.0"), ver("1.1.0", deprecated="broken"), ver("1.2.0")])
        same, _ = audit.upgrade_path(meta, "1.0.0")
        assert [step.version for step in same] == ["1.2.0"]

    def test_skips_yanked(self):
        meta = pkg(versions=[ver("1.0.0"), ver("1.1.0", yanked=True), ver("1.2.0")])
        same, _ = audit.upgrade_path(meta, "1.0.0")
        assert [step.version for step in same] == ["1.2.0"]

    def test_skips_blocked_license(self):
        meta = pkg(versions=[ver("1.0.0"), ver("1.1.0", license="AGPL-3.0-only"), ver("1.2.0")])
        same, _ = audit.upgrade_path(meta, "1.0.0")
        assert [step.version for step in same] == ["1.2.0"]

    def test_separates_major(self):
        meta = pkg(versions=[ver("1.0.0"), ver("2.0.0")])
        same, major = audit.upgrade_path(meta, "1.0.0")
        assert same == []
        assert [step.version for step in major] == ["2.0.0"]

    def test_no_safe_version(self):
        meta = pkg(versions=[ver("1.0.0"), ver("1.1.0", advisories=[adv()])])
        same, major = audit.upgrade_path(meta, "1.0.0")
        assert same == [] and major == []

    def test_limit(self):
        meta = pkg(versions=[ver("1.0.0")] + [ver(f"1.{index}.0") for index in range(1, 6)])
        same, _ = audit.upgrade_path(meta, "1.0.0", limit=2)
        assert len(same) == 2

    def test_unchecked_versions_not_offered(self):
        meta = pkg(versions=[ver("1.0.0"), ver("1.1.0", checked=False)])
        same, major = audit.upgrade_path(meta, "1.0.0")
        assert same == [] and major == []


class TestFixHints:
    def test_hints_above_current(self):
        meta = pkg(versions=[ver("1.0.0", advisories=[adv(fixed="1.1.0"), adv(ident="GHSA-b", fixed="1.2.0")]),
                             ver("1.1.0"), ver("1.2.0")])
        assert [item[0] for item in audit.fix_hints(meta, "1.0.0")] == ["1.1.0", "1.2.0"]

    def test_hint_below_current_ignored(self):
        meta = pkg(versions=[ver("1.0.0", advisories=[adv(fixed="0.9.0")]), ver("1.0.0")])
        assert audit.fix_hints(meta, "1.0.0") == []

    def test_hint_presence_flag(self):
        meta = pkg(versions=[ver("1.0.0", advisories=[adv(fixed="1.1.0"), adv(ident="GHSA-b", fixed="1.9.0")]),
                             ver("1.1.0")])
        hints = dict(audit.fix_hints(meta, "1.0.0"))
        assert hints["1.1.0"] is True
        assert hints["1.9.0"] is False

    def test_no_snapshot_version(self):
        assert audit.fix_hints(pkg(), "9.9.9") == []

    def test_withdrawn_ignored(self):
        meta = pkg(versions=[ver("1.0.0", advisories=[adv(fixed="1.1.0", withdrawn=True)])])
        assert audit.fix_hints(meta, "1.0.0") == []
