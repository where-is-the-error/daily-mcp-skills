"""버전·범위 해석 — npm semver 와 PEP 440 이 겹치는 부분."""

from __future__ import annotations

import pytest

from dep_guard.versions import (ALIAS, EXACT, GIT, PATH, RANGE, TAG, UNSUPPORTED, URL, WILDCARD,
                                is_prerelease, parse, parse_requirement, resolve, satisfies,
                                sort_versions, try_parse)


class TestParse:
    def test_simple(self):
        assert parse("1.2.3").release == (1, 2, 3)

    def test_leading_v(self):
        assert parse("v1.2.3").release == (1, 2, 3)

    def test_two_parts(self):
        assert parse("2.2").release == (2, 2)

    def test_epoch(self):
        assert parse("1!2.0.0").epoch == 1

    def test_prerelease(self):
        version = parse("2.0.0-rc.1")
        assert version.pre == ("rc", 1)
        assert is_prerelease(version)

    def test_prerelease_alpha_beta(self):
        assert parse("1.0.0a1").pre == ("a", 1)
        assert parse("1.0.0-beta2").pre == ("b", 2)

    def test_post_release(self):
        assert parse("1.0.post1").post == 1

    def test_build_metadata_ignored(self):
        assert parse("1.2.3+build.5") == parse("1.2.3")

    def test_local_pypi_version(self):
        assert parse("2024.1.15").release == (2024, 1, 15)

    def test_invalid(self):
        with pytest.raises(ValueError):
            parse("not-a-version")

    def test_invalid_empty(self):
        with pytest.raises(ValueError):
            parse("")

    def test_try_parse_none(self):
        assert try_parse("banana") is None

    def test_ordering_final_after_prerelease(self):
        assert parse("1.0.0") > parse("1.0.0-rc.1")

    def test_ordering_major(self):
        assert parse("2.0.0") > parse("1.99.99")

    def test_ordering_padding(self):
        assert parse("1.2") == parse("1.2.0")

    def test_ordering_post(self):
        assert parse("1.0.post1") > parse("1.0")

    def test_rc_before_rc2(self):
        assert parse("1.0.0-rc.1") < parse("1.0.0-rc.2")

    def test_alpha_before_beta(self):
        assert parse("1.0.0a1") < parse("1.0.0b1")

    def test_epoch_wins(self):
        assert parse("1!0.1.0") > parse("99.0.0")

    def test_major_minor_patch_properties(self):
        version = parse("3.4.5")
        assert (version.major, version.minor, version.patch) == (3, 4, 5)

    def test_short_version_properties(self):
        version = parse("3")
        assert (version.major, version.minor, version.patch) == (3, 0, 0)

    def test_sort_versions(self):
        assert sort_versions(["1.10.0", "1.2.0", "2.0.0"]) == ["1.2.0", "1.10.0", "2.0.0"]

    def test_sort_versions_keeps_broken_tail(self):
        assert sort_versions(["1.0.0", "weird", "0.9.0"])[-1] == "weird"

    def test_hash_and_equality(self):
        assert len({parse("1.0.0"), parse("1.0")}) == 1


class TestNpmRequirement:
    def test_exact(self):
        requirement = parse_requirement("4.17.20", "npm")
        assert requirement.kind == EXACT

    def test_exact_with_v(self):
        requirement = parse_requirement("v4.17.20", "npm")
        assert requirement.kind == EXACT
        assert requirement.constraints[0][1] == "4.17.20"

    def test_caret(self):
        requirement = parse_requirement("^4.17.20", "npm")
        assert requirement.kind == RANGE
        assert requirement.constraints == [(">=", "4.17.20"), ("<", "5.0.0")]

    def test_caret_zero_major(self):
        requirement = parse_requirement("^0.2.3", "npm")
        assert requirement.constraints == [(">=", "0.2.3"), ("<", "0.3.0")]

    def test_caret_zero_zero(self):
        requirement = parse_requirement("^0.0.3", "npm")
        assert requirement.constraints == [(">=", "0.0.3"), ("<", "0.0.4")]

    def test_tilde(self):
        requirement = parse_requirement("~1.2.3", "npm")
        assert requirement.constraints == [(">=", "1.2.3"), ("<", "1.3.0")]

    def test_tilde_major_only(self):
        requirement = parse_requirement("~1", "npm")
        assert requirement.constraints == [(">=", "1"), ("<", "2.0.0")]

    def test_gte(self):
        requirement = parse_requirement(">=1.2.3", "npm")
        assert requirement.constraints == [(">=", "1.2.3")]

    def test_x_range(self):
        requirement = parse_requirement("1.x", "npm")
        assert requirement.constraints == [(">=", "1.0.0"), ("<", "2.0.0")]

    def test_star(self):
        assert parse_requirement("*", "npm").kind == WILDCARD

    def test_latest_tag(self):
        requirement = parse_requirement("latest", "npm")
        assert requirement.kind == TAG

    def test_tag_uppercase(self):
        assert parse_requirement("LATEST", "npm").kind == TAG

    def test_git(self):
        assert parse_requirement("git+https://github.com/a/b.git#v1", "npm").kind == GIT

    def test_github_shorthand(self):
        assert parse_requirement("github:user/repo", "npm").kind == GIT

    def test_url(self):
        assert parse_requirement("https://example.com/a.tgz", "npm").kind == URL

    def test_file(self):
        assert parse_requirement("file:../lib", "npm").kind == PATH

    def test_workspace(self):
        assert parse_requirement("workspace:*", "npm").kind == PATH

    def test_alias(self):
        requirement = parse_requirement("npm:lodash@^4.0.0", "npm")
        assert requirement.kind == ALIAS
        assert requirement.target == "lodash@^4.0.0"

    def test_hyphen_range(self):
        requirement = parse_requirement("1.2.3 - 2.3.4", "npm")
        assert requirement.constraints == [(">=", "1.2.3"), ("<=", "2.3.4")]

    def test_union(self):
        requirement = parse_requirement("^1.0.0 || ^2.0.0", "npm")
        assert len(requirement.constraints) == 4

    def test_unsupported(self):
        assert parse_requirement("=>1.0", "npm").kind == UNSUPPORTED

    def test_empty(self):
        assert parse_requirement("", "npm").kind == UNSUPPORTED


class TestPythonRequirement:
    def test_exact(self):
        requirement = parse_requirement("==2.31.0", "pypi")
        assert requirement.kind == EXACT

    def test_compatible(self):
        requirement = parse_requirement("~=1.4.2", "pypi")
        assert requirement.constraints == [(">=", "1.4.2"), ("<", "1.5.0")]

    def test_compatible_needs_two_parts(self):
        assert parse_requirement("~=1", "pypi").kind == UNSUPPORTED

    def test_comma_and(self):
        requirement = parse_requirement(">=1.0,<2.0", "pypi")
        assert requirement.constraints == [(">=", "1.0"), ("<", "2.0")]

    def test_not_equal(self):
        requirement = parse_requirement("!=1.5.0", "pypi")
        assert requirement.constraints == [("!=", "1.5.0")]

    def test_wildcard(self):
        requirement = parse_requirement("==1.4.*", "pypi")
        assert requirement.kind == RANGE
        assert requirement.constraints == [("prefix", "1.4.")]

    def test_arbitrary_equality(self):
        requirement = parse_requirement("===1.0", "pypi")
        assert requirement.constraints == [("=", "1.0")]

    def test_git(self):
        assert parse_requirement("git+https://github.com/a/b", "pypi").kind == GIT

    def test_url(self):
        assert parse_requirement("https://example.com/x.whl", "pypi").kind == URL

    def test_path(self):
        assert parse_requirement("./local", "pypi").kind == PATH

    def test_unsupported(self):
        assert parse_requirement("what is this", "pypi").kind == UNSUPPORTED

    def test_single_greater(self):
        assert parse_requirement(">1.0", "pypi").constraints == [(">", "1.0")]


class TestSatisfies:
    def test_caret_includes(self):
        assert satisfies(parse("4.17.21"), parse_requirement("^4.17.20", "npm"))

    def test_caret_excludes_next_major(self):
        assert not satisfies(parse("5.0.0"), parse_requirement("^4.17.20", "npm"))

    def test_caret_zero_excludes_next_minor(self):
        assert not satisfies(parse("0.3.0"), parse_requirement("^0.2.3", "npm"))

    def test_tilde_excludes_next_minor(self):
        assert not satisfies(parse("1.3.0"), parse_requirement("~1.2.3", "npm"))

    def test_python_range(self):
        requirement = parse_requirement(">=3.8,<4.0", "pypi")
        assert satisfies(parse("3.12"), requirement)
        assert not satisfies(parse("4.1"), requirement)

    def test_not_equal(self):
        requirement = parse_requirement("!=1.5.0", "pypi")
        assert not satisfies(parse("1.5.0"), requirement)
        assert satisfies(parse("1.5.1"), requirement)

    def test_prefix(self):
        assert satisfies(parse("1.4.9"), parse_requirement("==1.4.*", "pypi"))
        assert not satisfies(parse("1.5.0"), parse_requirement("==1.4.*", "pypi"))

    def test_wildcard_matches_all(self):
        assert satisfies(parse("99.0.0"), parse_requirement("*", "npm"))

    def test_git_never_satisfies(self):
        assert not satisfies(parse("1.0.0"), parse_requirement("git+https://x", "npm"))

    def test_broken_value_never_satisfies(self):
        assert not satisfies(parse("1.0.0"), parse_requirement("=>1.0", "npm"))


class TestResolve:
    def test_exact_present(self):
        assert resolve(["1.0.0", "2.0.0"], parse_requirement("2.0.0", "npm")) == "2.0.0"

    def test_exact_absent(self):
        assert resolve(["1.0.0"], parse_requirement("2.0.0", "npm")) == "2.0.0"

    def test_highest_in_range(self):
        assert resolve(["1.0.0", "1.2.0", "1.9.0", "2.0.0"],
                       parse_requirement("^1.0.0", "npm")) == "1.9.0"

    def test_skips_prerelease(self):
        assert resolve(["1.0.0", "1.1.0-rc.1"], parse_requirement("^1.0.0", "npm")) == "1.0.0"

    def test_prerelease_if_only_option(self):
        assert resolve(["1.1.0-rc.1"], parse_requirement("^1.0.0", "npm")) == "1.1.0-rc.1"

    def test_no_match(self):
        assert resolve(["2.0.0"], parse_requirement("^1.0.0", "npm")) is None

    def test_unsupported_kind(self):
        assert resolve(["1.0.0"], parse_requirement("latest", "npm")) is None

    def test_wildcard_picks_highest_stable(self):
        assert resolve(["1.0.0", "3.0.0", "4.0.0-beta"], parse_requirement("*", "npm")) == "3.0.0"
