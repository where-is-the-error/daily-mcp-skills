"""`uses:` 분류 — 무엇을, 어디서, 얼마나 고정해서 부르는가."""

from __future__ import annotations

import pytest

from ci_guard import refs

SHA = "0123456789abcdef0123456789abcdef01234567"


class TestParseUses:
    def test_plain_action(self):
        ref = refs.parse_uses("actions/checkout@v4")
        assert ref.kind == "action"
        assert ref.name == "actions/checkout"
        assert ref.ref == "v4"
        assert ref.pin == "tag"

    def test_subpath(self):
        ref = refs.parse_uses("org/repo/path/to/action@main")
        assert ref.name == "org/repo"
        assert ref.subpath == "path/to/action"
        assert ref.pin == "branch"

    def test_full_sha_is_pinned(self):
        ref = refs.parse_uses(f"actions/checkout@{SHA}")
        assert ref.pin == "sha"
        assert ref.pinned

    def test_short_sha(self):
        ref = refs.parse_uses("actions/checkout@0123456")
        assert ref.pin == "short-sha"
        assert not ref.pinned

    def test_branch_head(self):
        assert refs.parse_uses("actions/checkout@HEAD").pin == "branch"

    def test_refs_heads_form(self):
        assert refs.parse_uses("actions/checkout@refs/heads/main").pin == "branch"

    def test_docker_with_tag(self):
        ref = refs.parse_uses("docker://alpine:3.19")
        assert ref.kind == "docker"
        assert ref.image == "alpine"
        assert ref.ref == "3.19"
        assert ref.pin == "tag"

    def test_docker_with_registry_port(self):
        ref = refs.parse_uses("docker://ghcr.io/owner/image:1.0")
        assert ref.image == "ghcr.io/owner/image"
        assert ref.ref == "1.0"

    def test_docker_digest(self):
        ref = refs.parse_uses(f"docker://alpine@sha256:{SHA}")
        assert ref.pin == "digest"
        assert ref.pinned

    def test_docker_without_tag(self):
        assert refs.parse_uses("docker://alpine").pin == "tagless"

    def test_local(self):
        ref = refs.parse_uses("./tools/hello")
        assert ref.kind == "local"
        assert ref.pinned

    def test_local_parent(self):
        assert refs.parse_uses("../shared/action").kind == "local"

    def test_root_shorthand(self):
        ref = refs.parse_uses("$/ .github/actions/x".replace(" ", ""))
        assert ref.kind == "local"
        assert ref.subpath == "/.github/actions/x"
        assert ref.pinned

    def test_expression(self):
        ref = refs.parse_uses("actions/checkout@${{ github.ref }}")
        assert ref.kind == "expression"

    def test_missing_at(self):
        ref = refs.parse_uses("actions/checkout")
        assert ref.kind == "invalid"

    def test_missing_owner(self):
        assert refs.parse_uses("checkout@v4").kind == "invalid"

    def test_empty(self):
        assert refs.parse_uses("").kind == "invalid"

    def test_major(self):
        assert refs.parse_uses("actions/checkout@v4").major == 4
        assert refs.parse_uses("actions/checkout@v12.1.0").major == 12
        assert refs.parse_uses("actions/checkout@main").major is None


class TestPinningFacts:
    def test_uppercase_sha_is_not_pinned(self):
        # GitHub 은 소문자 SHA 를 쓴다 — 대문자는 태그로 본다 (넓게 잡지 않는다)
        assert refs.parse_uses("actions/checkout@" + SHA.upper()).pin == "tag"

    def test_all_known_actions_have_a_major(self):
        for name, major in refs.POPULAR_ACTIONS.items():
            assert major >= 1
            assert "/" in name

    def test_deprecated_thresholds_are_known_actions(self):
        for name in refs.DEPRECATED_BELOW:
            assert name in refs.POPULAR_ACTIONS


class TestOidc:
    def test_aws(self):
        assert refs.is_oidc_action("aws-actions/configure-aws-credentials@v4")

    def test_google(self):
        assert refs.is_oidc_action("google-github-actions/auth@v2")

    def test_sigstore(self):
        assert refs.is_oidc_action("sigstore/cosign-installer@v3")

    def test_checkout_is_not(self):
        assert not refs.is_oidc_action("actions/checkout@v4")


class TestTyposquat:
    def test_missing_letter(self):
        assert refs.typosquat_of("actons/checkout", "actons") == "actions/checkout"

    def test_exact_name_is_fine(self):
        assert refs.typosquat_of("actions/checkout", "actions") == ""

    def test_owner_one_letter(self):
        assert refs.typosquat_of("action/setup-node", "action") == "actions/setup-node"

    def test_unrelated(self):
        assert refs.typosquat_of("acme/deploy", "acme") == ""

    def test_edit_distance(self):
        assert refs.edit_distance("checkout", "checkout") == 0
        assert refs.edit_distance("checkout", "checkot") == 1
        assert refs.edit_distance("abcdef", "abc") == 99


def test_looks_like_action():
    assert refs.looks_like_action("actions/checkout")
    assert not refs.looks_like_action("checkout")
    assert not refs.looks_like_action("docker://alpine")
