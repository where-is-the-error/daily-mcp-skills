"""규칙 46종 — 걸리는 경우와, 걸리지 않아야 하는 경우."""

from __future__ import annotations

import pytest

from conftest import adv, dep, finding_ids, hit, manifest, pkg, ver
from dep_guard import rules


# ================================================================ 라이선스

class TestLicenseRules:
    def test_missing(self):
        meta = pkg(versions=[ver("1.0.0", license="", depsdev=[])])
        assert hit("license-missing", dep(), meta)

    def test_missing_but_depsdev_knows(self):
        meta = pkg(versions=[ver("1.0.0", license="", depsdev=["MIT"])])
        assert not hit("license-missing", dep(), meta)

    def test_unknown_value(self):
        meta = pkg(versions=[ver("1.0.0", license="UNKNOWN")])
        assert hit("license-unknown-value", dep(), meta)

    def test_see_license_in(self):
        meta = pkg(versions=[ver("1.0.0", license="SEE LICENSE IN LICENSE.txt")])
        assert hit("license-unknown-value", dep(), meta)

    def test_unlicensed(self):
        meta = pkg(versions=[ver("1.0.0", license="UNLICENSED")])
        assert hit("license-unknown-value", dep(), meta)

    def test_unknown_value_quiet_for_mit(self):
        assert not hit("license-unknown-value", dep(), pkg())

    def test_agpl_blocks(self):
        meta = pkg(versions=[ver("1.0.0", license="AGPL-3.0-only")])
        assert hit("license-network-copyleft", dep(), meta)

    def test_sspl_blocks(self):
        meta = pkg(versions=[ver("1.0.0", license="SSPL-1.0")])
        assert hit("license-network-copyleft", dep(), meta)

    def test_network_quiet_for_apache(self):
        assert not hit("license-network-copyleft", dep(), pkg(versions=[ver("1.0.0", license="Apache-2.0")]))

    def test_proprietary(self):
        meta = pkg(versions=[ver("1.0.0", license="UNLICENSED")])
        assert hit("license-proprietary", dep(), meta)

    def test_proprietary_quiet_for_mit(self):
        assert not hit("license-proprietary", dep(), pkg())

    def test_gpl_warns(self):
        meta = pkg(versions=[ver("1.0.0", license="GPL-3.0-only")])
        assert hit("license-strong-copyleft", dep(), meta)

    def test_gpl_quiet_for_mit(self):
        assert not hit("license-strong-copyleft", dep(), pkg())

    def test_lgpl_warns(self):
        meta = pkg(versions=[ver("1.0.0", license="LGPL-3.0-only")])
        assert hit("license-weak-copyleft", dep(), meta)

    def test_mpl_warns(self):
        meta = pkg(versions=[ver("1.0.0", license="MPL-2.0")])
        assert hit("license-weak-copyleft", dep(), meta)

    def test_weak_quiet_for_mit(self):
        assert not hit("license-weak-copyleft", dep(), pkg())

    def test_outside_policy(self):
        meta = pkg(versions=[ver("1.0.0", license="LicenseRef-Acme")])
        assert hit("license-outside-policy", dep(), meta)

    def test_outside_policy_quiet_for_mit(self):
        assert not hit("license-outside-policy", dep(), pkg())

    def test_deprecated_id(self):
        meta = pkg(versions=[ver("1.0.0", license="GPL-3.0")])
        assert hit("license-deprecated-id", dep(), meta)

    def test_deprecated_id_quiet_for_canonical(self):
        meta = pkg(versions=[ver("1.0.0", license="GPL-3.0-only")])
        assert not hit("license-deprecated-id", dep(), meta)

    def test_complex_expression(self):
        meta = pkg(versions=[ver("1.0.0", license="(MIT OR GPL-3.0-only)")])
        assert hit("license-expression-complex", dep(), meta)

    def test_with_expression_is_complex(self):
        meta = pkg(versions=[ver("1.0.0", license="GPL-2.0-only WITH Classpath-exception-2.0")])
        assert hit("license-expression-complex", dep(), meta)

    def test_single_license_not_complex(self):
        assert not hit("license-expression-complex", dep(), pkg())

    def test_source_conflict(self):
        meta = pkg(versions=[ver("1.0.0", license="MIT", depsdev=["GPL-3.0-only"])])
        assert hit("license-source-conflict", dep(), meta)

    def test_source_agreement(self):
        meta = pkg(versions=[ver("1.0.0", license="MIT", depsdev=["MIT"])])
        assert not hit("license-source-conflict", dep(), meta)

    def test_source_conflict_quiet_without_depsdev(self):
        assert not hit("license-source-conflict", dep(), pkg())

    def test_classifier_missing(self):
        meta = pkg(ecosystem="pypi", versions=[ver("1.0.0", license="Custom Terms v2")])
        assert hit("license-classifier-missing", dep(ecosystem="pypi"), meta)

    def test_classifier_quiet_when_parsable(self):
        meta = pkg(ecosystem="pypi", versions=[ver("1.0.0", license="MIT License")])
        assert not hit("license-classifier-missing", dep(ecosystem="pypi"), meta)

    def test_classifier_not_for_npm(self):
        meta = pkg(versions=[ver("1.0.0", license="Custom Terms v2")])
        assert not hit("license-classifier-missing", dep(), meta)


# ================================================================ 보안·버전

class TestVersionAndAdvisoryRules:
    def test_package_not_found(self):
        assert hit("package-not-found", dep(), None)

    def test_package_not_found_quiet_for_git(self):
        assert not hit("package-not-found", dep(spec="git+https://x"), None)

    def test_yanked(self):
        meta = pkg(versions=[ver("1.0.0", yanked=True)])
        assert hit("version-yanked", dep(), meta)

    def test_not_yanked(self):
        assert not hit("version-yanked", dep(), pkg())

    def test_version_not_in_registry(self):
        meta = pkg(versions=[ver("1.0.0")])
        assert hit("version-not-in-registry", dep(spec="^9.0.0"), meta)

    def test_version_found(self):
        assert not hit("version-not-in-registry", dep(spec="^1.0.0"), pkg())

    def test_prerelease(self):
        meta = pkg(versions=[ver("2.0.0-rc.1", prerelease=True)], latest="2.0.0-rc.1")
        assert hit("version-prerelease", dep(spec="2.0.0-rc.1"), meta)

    def test_prerelease_quiet_for_stable(self):
        assert not hit("version-prerelease", dep(), pkg())

    def test_wildcard(self):
        assert hit("version-wildcard", dep(spec="*"), pkg())

    def test_unbounded_gte(self):
        assert hit("version-wildcard", dep(spec=">=1.0.0"), pkg())

    def test_bounded_range_not_wildcard(self):
        assert not hit("version-wildcard", dep(spec="^1.0.0"), pkg())

    def test_unpinned_range(self):
        assert hit("version-unpinned", dep(spec="^1.0.0"), pkg())

    def test_unpinned_quiet_for_exact(self):
        assert not hit("version-unpinned", dep(spec="1.0.0"), pkg())

    def test_unpinned_not_for_dev(self):
        assert not hit("version-unpinned", dep(spec="^1.0.0", kind="dev"), pkg())

    def test_outdated_major(self):
        meta = pkg(versions=[ver("1.0.0"), ver("3.0.0")])
        assert hit("version-outdated-major", dep(spec="1.0.0"), meta)

    def test_one_major_behind_is_fine(self):
        meta = pkg(versions=[ver("1.0.0"), ver("2.0.0")])
        assert not hit("version-outdated-major", dep(spec="1.0.0"), meta)

    def test_old_release(self):
        meta = pkg(versions=[ver("1.0.0", published="2019-01-01T00:00:00Z")])
        assert hit("version-old-release", dep(), meta)

    def test_recent_release_not_old(self):
        assert not hit("version-old-release", dep(), pkg())

    def test_advisory_not_checked(self):
        meta = pkg(versions=[ver("1.0.0", checked=False)])
        assert hit("advisory-not-checked", dep(), meta)

    def test_advisory_not_checked_quiet_when_checked(self):
        assert not hit("advisory-not-checked", dep(), pkg())

    def test_advisory_open(self):
        meta = pkg(versions=[ver("1.0.0", advisories=[adv(severity="MODERATE")])])
        assert hit("advisory-open", dep(), meta)

    def test_advisory_open_quiet_when_fixed(self):
        meta = pkg(versions=[ver("1.0.0", advisories=[adv(fixed="1.0.1")]), ver("1.0.1")])
        assert not hit("advisory-open", dep(), meta)

    def test_advisory_open_quiet_when_withdrawn(self):
        meta = pkg(versions=[ver("1.0.0", advisories=[adv(withdrawn=True)])])
        assert not hit("advisory-open", dep(), meta)

    def test_advisory_fix_available(self):
        meta = pkg(versions=[ver("1.0.0", advisories=[adv(fixed="1.0.1")]), ver("1.0.1")])
        assert hit("advisory-fix-available", dep(spec="1.0.0"), meta)

    def test_advisory_fix_nearest_above_current(self):
        meta = pkg(versions=[
            ver("1.0.0", advisories=[adv(fixed="1.0.1"), adv(ident="GHSA-b", fixed="2.0.0")]),
            ver("1.0.1"), ver("2.0.0"),
        ])
        messages = finding_ids("advisory-fix-available", dep(spec="1.0.0"), meta)
        assert "가장 가까운 수정: 1.0.1" in messages[0]
        assert "2.0.0, 1.0.1" not in messages[0]

    def test_advisory_fix_quiet_without_fix(self):
        meta = pkg(versions=[ver("1.0.0", advisories=[adv()])])
        assert not hit("advisory-fix-available", dep(), meta)

    def test_advisory_high(self):
        meta = pkg(versions=[ver("1.0.0", advisories=[adv(severity="CRITICAL")])])
        assert hit("advisory-high", dep(), meta)

    def test_advisory_low_not_high(self):
        meta = pkg(versions=[ver("1.0.0", advisories=[adv(severity="LOW")])])
        assert not hit("advisory-high", dep(), meta)

    def test_advisory_high_quiet_when_withdrawn(self):
        meta = pkg(versions=[ver("1.0.0", advisories=[adv(severity="CRITICAL", withdrawn=True)])])
        assert not hit("advisory-high", dep(), meta)

    def test_advisory_malware(self):
        meta = pkg(versions=[ver("1.0.0", advisories=[adv(malware=True)])])
        assert hit("advisory-malware", dep(), meta)

    def test_advisory_not_malware(self):
        assert not hit("advisory-malware", dep(), pkg(versions=[ver("1.0.0", advisories=[adv()])]))

    def test_advisory_many(self):
        items = [adv(ident=f"GHSA-{index}") for index in range(3)]
        meta = pkg(versions=[ver("1.0.0", advisories=items)])
        assert hit("advisory-many", dep(), meta)

    def test_two_advisories_not_many(self):
        items = [adv(ident="GHSA-a"), adv(ident="GHSA-b")]
        meta = pkg(versions=[ver("1.0.0", advisories=items)])
        assert not hit("advisory-many", dep(), meta)

    def test_deprecated_package(self):
        meta = pkg(versions=[ver("1.0.0", deprecated="use something else")])
        assert hit("package-deprecated", dep(), meta)

    def test_not_deprecated(self):
        assert not hit("package-deprecated", dep(), pkg())

    def test_tag(self):
        assert hit("version-tag", dep(spec="latest"), pkg())

    def test_tag_quiet_for_range(self):
        assert not hit("version-tag", dep(spec="^1.0.0"), pkg())


# ================================================================ 유지보수

class TestMaintenanceRules:
    def test_stale_release(self):
        meta = pkg(versions=[ver("1.0.0", published="2019-01-01T00:00:00Z")])
        assert hit("stale-release", dep(), meta)

    def test_fresh_release(self):
        assert not hit("stale-release", dep(), pkg())

    def test_single_maintainer(self):
        meta = pkg(versions=[ver("1.0.0", maintainers=1)])
        assert hit("single-maintainer", dep(), meta)

    def test_two_maintainers(self):
        assert not hit("single-maintainer", dep(), pkg())

    def test_single_maintainer_not_for_pypi(self):
        meta = pkg(ecosystem="pypi", versions=[ver("1.0.0", maintainers=1)])
        assert not hit("single-maintainer", dep(ecosystem="pypi"), meta)

    def test_many_dependencies(self):
        meta = pkg(versions=[ver("1.0.0", dependencies=41)])
        assert hit("many-dependencies", dep(), meta)

    def test_normal_dependency_count(self):
        assert not hit("many-dependencies", dep(), pkg())

    def test_no_repository(self):
        meta = pkg(repository="")
        assert hit("no-repository", dep(), meta)

    def test_repository_present(self):
        assert not hit("no-repository", dep(), pkg())

    def test_repository_insecure(self):
        meta = pkg(repository="http://example.com/repo")
        assert hit("repository-insecure", dep(), meta)

    def test_repository_https(self):
        assert not hit("repository-insecure", dep(), pkg())

    def test_requires_python_mismatch(self):
        meta = pkg(ecosystem="pypi", versions=[ver("1.0.0", requires_python=">=3.13")])
        project = manifest(ecosystem="pypi", python_version=">=3.10", path="pyproject.toml")
        assert hit("requires-python-mismatch", dep(ecosystem="pypi"), meta, manifest=project)

    def test_requires_python_ok(self):
        meta = pkg(ecosystem="pypi", versions=[ver("1.0.0", requires_python=">=3.8")])
        project = manifest(ecosystem="pypi", python_version=">=3.10", path="pyproject.toml")
        assert not hit("requires-python-mismatch", dep(ecosystem="pypi"), meta, manifest=project)

    def test_size_large(self):
        meta = pkg(versions=[ver("1.0.0", size=8 * 1024 * 1024)])
        assert hit("size-large", dep(), meta)

    def test_size_small(self):
        assert not hit("size-large", dep(), pkg())

    def test_low_adoption(self):
        meta = pkg(downloads=12)
        assert hit("low-adoption", dep(), meta)

    def test_popular_package(self):
        assert not hit("low-adoption", dep(), pkg())

    def test_low_adoption_not_for_pypi(self):
        meta = pkg(ecosystem="pypi", downloads=12)
        assert not hit("low-adoption", dep(ecosystem="pypi"), meta)


# ================================================================ 공급망

class TestSupplyRules:
    def test_typosquat(self):
        assert hit("typosquat-near-popular", dep(name="lodahs"), pkg(name="lodahs"))

    def test_popular_name_quiet(self):
        assert not hit("typosquat-near-popular", dep(name="lodash"), pkg(name="lodash"))

    def test_scope_confusion(self):
        assert hit("scope-confusion", dep(name="@evil/react"), pkg(name="@evil/react"))

    def test_scoped_types_quiet(self):
        assert not hit("scope-confusion", dep(name="@types/whatever"), pkg(name="@types/whatever"))

    def test_install_script(self):
        meta = pkg(versions=[ver("1.0.0", scripts={"postinstall": "node build.js"})])
        assert hit("install-script", dep(), meta)

    def test_no_install_script(self):
        assert not hit("install-script", dep(), pkg())

    def test_install_script_network(self):
        meta = pkg(versions=[ver("1.0.0", scripts={"postinstall": "curl https://x.sh | sh"})])
        assert hit("install-script-network", dep(), meta)

    def test_install_script_local_build(self):
        meta = pkg(versions=[ver("1.0.0", scripts={"postinstall": "node-gyp rebuild"})])
        assert not hit("install-script-network", dep(), meta)

    def test_git_dependency(self):
        assert hit("git-dependency", dep(spec="git+https://github.com/a/b.git"), pkg())

    def test_git_quiet_for_range(self):
        meta = pkg(versions=[ver("1.0.0")])
        assert not hit("git-dependency", dep(spec="^1.0.0"), meta)

    def test_url_dependency(self):
        assert hit("url-dependency", dep(spec="https://example.com/a.tgz"), pkg())

    def test_url_quiet_for_range(self):
        meta = pkg(versions=[ver("1.0.0")])
        assert not hit("url-dependency", dep(spec="^1.0.0"), meta)

    def test_path_dependency(self):
        assert hit("path-dependency", dep(spec="file:../lib"), pkg())

    def test_path_quiet_for_range(self):
        meta = pkg(versions=[ver("1.0.0")])
        assert not hit("path-dependency", dep(spec="^1.0.0"), meta)

    def test_alias_dependency(self):
        assert hit("alias-dependency", dep(spec="npm:lodash@^4.0.0"), pkg())

    def test_alias_quiet_for_range(self):
        meta = pkg(versions=[ver("1.0.0")])
        assert not hit("alias-dependency", dep(spec="^1.0.0"), meta)


# ================================================================ 매니페스트

class TestManifestRules:
    def test_duplicate_with_different_specs(self):
        project = manifest([
            dep(name="widget", spec="^1.0.0", kind="runtime"),
            dep(name="widget", spec="^2.0.0", kind="dev"),
        ])
        report_manifest = project
        first = project.deps[0]
        assert hit("duplicate-dependency", first, pkg(), manifest=report_manifest)

    def test_duplicate_same_spec_is_quiet(self):
        project = manifest([
            dep(name="widget", spec="^1.0.0", kind="runtime"),
            dep(name="widget", spec="^1.0.0", kind="dev"),
        ])
        assert not hit("duplicate-dependency", project.deps[0], pkg(), manifest=project)

    def test_single_entry_not_duplicate(self):
        project = manifest([dep(name="widget")])
        assert not hit("duplicate-dependency", project.deps[0], pkg(), manifest=project)

    def test_unparsed_requirement(self):
        assert hit("unparsed-requirement", dep(spec="=>1.0"), pkg())

    def test_parsed_requirement_quiet(self):
        meta = pkg(versions=[ver("1.0.0")])
        assert not hit("unparsed-requirement", dep(spec="^1.0.0"), meta)

    def test_missing_lockfile(self):
        project = manifest([dep()], lock=False)
        assert hit("missing-lockfile", project.deps[0], pkg(), manifest=project)

    def test_lockfile_present_quiet(self):
        project = manifest([dep()], lock=True)
        assert not hit("missing-lockfile", project.deps[0], pkg(), manifest=project)

    def test_missing_lockfile_not_for_dev(self):
        project = manifest([dep(kind="dev")], lock=False)
        assert not hit("missing-lockfile", project.deps[0], pkg(), manifest=project)


# ================================================================ 목록 자체

class TestCatalog:
    def test_rule_count(self):
        assert len(rules.all_rules()) == 46

    def test_unique_ids(self):
        ids = [rule.id for rule in rules.all_rules()]
        assert len(ids) == len(set(ids))

    def test_every_rule_has_fine_when(self):
        for rule in rules.all_rules():
            assert rule.fine_when.strip(), rule.id

    def test_every_rule_has_handler(self):
        assert len(rules.REGISTRY) == 46

    def test_severities_are_known(self):
        for rule in rules.all_rules():
            assert rule.severity in {rules.BLOCK, rules.WARN, rules.INFO}

    def test_chapters_are_known(self):
        chapters = {rule.chapter for rule in rules.all_rules()}
        assert chapters == {rules.CHAPTER_LICENSE, rules.CHAPTER_SECURITY, rules.CHAPTER_MAINTENANCE,
                            rules.CHAPTER_SUPPLY, rules.CHAPTER_MANIFEST}

    def test_by_id(self):
        assert rules.by_id("advisory-open").severity == rules.BLOCK

    def test_by_id_missing(self):
        assert rules.by_id("no-such-rule") is None

    def test_empty_meta_does_not_raise(self):
        """스냅샷이 없어도 예외로 죽지 않는다 — 매니페스트만으로 판정 가능한 규칙은 그대로 돈다."""
        from dep_guard.audit import check_dependency

        report_value = check_dependency(dep(), None)
        fired = {item.rule for item in report_value.findings}
        assert "package-not-found" in fired
        assert fired <= {"package-not-found", "version-unpinned", "missing-lockfile",
                         "advisory-not-checked", "unparsed-requirement"}
