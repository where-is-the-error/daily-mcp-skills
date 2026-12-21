"""CSP — 지시어·토큰 분류, 폴백, nonce/hash/strict-dynamic, 정책 교집합."""

from __future__ import annotations

from headers_guard.csp import (CSPAnalysis, Policy, analyze_csp, allows_scheme, allows_wildcard_hosts,
                               classify_token, effective, has_nonce_or_hash, parse_policy,
                               split_policies, strict_dynamic_effective, unsafe_inline_effective,
                               wildcard_subdomains)


def test_split_policies_respects_single_quotes():
    pieces = split_policies(["default-src 'self', script-src 'self' 'nonce-a,b'"])
    assert pieces == ["default-src 'self'", "script-src 'self' 'nonce-a,b'"]
    assert split_policies(["  ", ""]) == []
    assert split_policies(["a; b", "c"]) == ["a; b", "c"]


def test_classify_tokens():
    assert classify_token("*").kind == "wildcard"
    assert classify_token("'none'").kind == "none"
    assert classify_token("'self'").kind == "keyword"
    assert classify_token("'unsafe-inline'").kind == "keyword"
    assert classify_token("'nonce-abc123'").kind == "nonce"
    assert classify_token("'sha256-abc='").kind == "hash"
    assert classify_token("'unsafe-inlin'").kind == "unknown_keyword"
    assert classify_token("self").kind == "unquoted_keyword"
    assert classify_token("https:").kind == "scheme"
    assert classify_token("data:").kind == "scheme"
    assert classify_token("https://cdn.example.com").kind == "host"
    assert classify_token("cdn.example.com").kind == "host"
    assert classify_token("*.example.com").kind == "host"
    assert classify_token("localhost:3000").kind == "host"
    assert classify_token("https://cdn.example.com/x").kind == "host"
    assert classify_token("weird$$").kind == "other"


def test_parse_policy_first_directive_wins_and_flags():
    p = parse_policy("script-src 'self'; script-src *; unknown-thing x; referrer no-referrer; ;")
    assert p.tokens("script-src")[0].raw == "'self'"
    assert p.duplicates == ["script-src"]
    assert p.unknown_directives == ["unknown-thing"]
    assert p.deprecated_directives == ["referrer"]
    assert p.empty_parts == 2
    assert p.order == ["script-src", "unknown-thing", "referrer"]


def test_parse_policy_bad_names_and_case():
    p = parse_policy("DEFAULT-SRC 'none'; bad.name x; 123: none")
    assert "default-src" in p.directives
    assert p.bad_names == ["bad.name", "123:"]


def test_fallback_chains():
    p = parse_policy("default-src 'self'; script-src https://a.test; child-src https://b.test")
    assert effective(p, "script-src-elem") == ("script-src", p.tokens("script-src"))
    assert effective(p, "script-src-attr")[0] == "script-src"
    assert effective(p, "style-src")[0] == "default-src"
    assert effective(p, "img-src")[0] == "default-src"
    assert effective(p, "worker-src")[0] == "child-src"
    assert effective(p, "frame-src")[0] == "child-src"


def test_no_fallback_for_document_directives():
    p = parse_policy("default-src 'none'")
    for directive in ("frame-ancestors", "base-uri", "form-action", "sandbox", "report-to"):
        assert effective(p, directive) == (None, [])


def test_unsafe_inline_neutralized_by_nonce_hash_or_strict_dynamic():
    nonce = parse_policy("script-src 'unsafe-inline' 'nonce-abc'").tokens("script-src")
    assert not unsafe_inline_effective(nonce)
    assert has_nonce_or_hash(nonce)

    hashed = parse_policy("script-src 'unsafe-inline' 'sha256-abc='").tokens("script-src")
    assert not unsafe_inline_effective(hashed)

    strict = parse_policy("script-src 'unsafe-inline' 'strict-dynamic'").tokens("script-src")
    assert not unsafe_inline_effective(strict)

    plain = parse_policy("script-src 'unsafe-inline' 'self'").tokens("script-src")
    assert unsafe_inline_effective(plain)


def test_strict_dynamic_effective_requires_nonce_or_hash():
    with_nonce = parse_policy("script-src 'strict-dynamic' 'nonce-x'").tokens("script-src")
    assert strict_dynamic_effective(with_nonce)
    alone = parse_policy("script-src 'strict-dynamic' https:").tokens("script-src")
    assert not strict_dynamic_effective(alone)
    assert allows_wildcard_hosts(alone)


def test_wildcard_and_scheme_and_subdomains():
    tokens = parse_policy("script-src *").tokens("script-src")
    assert allows_wildcard_hosts(tokens)
    scheme = parse_policy("script-src https:").tokens("script-src")
    assert allows_wildcard_hosts(scheme)
    assert allows_scheme(parse_policy("script-src https: data:").tokens("script-src"), "data")
    hosts = parse_policy("script-src *.example.com cdn.shop.test").tokens("script-src")
    assert wildcard_subdomains(hosts) == ["*.example.com"]
    assert not allows_wildcard_hosts(hosts)
    # strict-dynamic + nonce 는 호스트·스킴을 통째로 무시한다
    strict = parse_policy("script-src 'nonce-x' 'strict-dynamic' https: * data:").tokens("script-src")
    assert not allows_wildcard_hosts(strict)
    assert not allows_scheme(strict, "data")


def test_combined_unsafe_inline_across_policies_is_intersection():
    a = analyze_csp(["script-src 'unsafe-inline'"])
    assert a.combined_permits_unsafe_inline() is True
    assert a.any_unsafe_inline_ignored() is False

    b = analyze_csp(["script-src 'unsafe-inline'", "script-src 'nonce-x'"])
    assert b.policy_count == 2
    assert b.combined_permits_unsafe_inline() is False
    assert b.any_unsafe_inline_raw() is True
    assert b.any_unsafe_inline_ignored() is False  # 다른 정책이 막고 있음

    d = analyze_csp(["script-src 'unsafe-inline' 'nonce-x'"])
    assert d.any_unsafe_inline_raw() and d.any_unsafe_inline_ignored()
    assert not d.combined_permits_unsafe_inline()

    c = analyze_csp(["script-src 'self'", "script-src 'unsafe-inline'"])
    assert c.combined_permits_unsafe_inline() is False
    assert c.any_unsafe_inline_raw() is True
    assert c.any_unsafe_inline_ignored() is False  # 다른 정책이 막고 있음

    d = analyze_csp(["script-src 'unsafe-inline' 'nonce-x'"])
    assert d.any_unsafe_inline_raw() and d.any_unsafe_inline_ignored()
    assert not d.combined_permits_unsafe_inline()


def test_script_unrestricted_and_report_only():
    only_default = analyze_csp(["img-src 'self'"])
    assert only_default.present and only_default.script_unrestricted
    assert only_default.script_restricting() == []

    report_only = analyze_csp([], ["default-src 'none'; script-src 'self'"])
    assert not report_only.present and report_only.report_only_present
    assert report_only.report_only[0].has("script-src")


def test_object_base_form_frame_helpers():
    a = analyze_csp(["default-src 'none'; object-src 'none'; base-uri 'none'; "
                     "form-action 'self'; frame-ancestors 'none'"])
    assert a.object_blocked() and a.object_defined()
    assert a.base_uri_defined() and not a.base_uri_wildcard()
    assert a.form_action_defined() and not a.form_action_wildcard()
    assert a.frame_ancestors_present and a.frame_ancestors_none()
    assert not a.frame_ancestors_all_allow_all()
    assert a.frame_ancestors_invalid() == []

    b = analyze_csp(["default-src 'self'; object-src https:; base-uri *; form-action *; "
                     "frame-ancestors * http:"])
    assert not b.object_blocked() and b.object_defined()
    assert b.base_uri_wildcard() and b.form_action_wildcard()
    assert b.frame_ancestors_all_allow_all() and b.frame_ancestors_has_http()


def test_frame_ancestors_self_only_and_two_policies():
    a = analyze_csp(["frame-ancestors 'self'"])
    assert a.frame_ancestors_self_only()
    # 한 정책이 'none' 이면 교집합은 막힘 — '*' 정책이 있어도 all_allow_all 아님
    b = analyze_csp(["frame-ancestors 'none'", "frame-ancestors *"])
    assert b.frame_ancestors_present
    assert not b.frame_ancestors_all_allow_all()
    assert b.frame_ancestors_none()
    # 둘 다 * 일 때만 모두 허용
    c = analyze_csp(["frame-ancestors *", "frame-ancestors https:"])
    assert c.frame_ancestors_all_allow_all()


def test_frame_ancestors_invalid_cases():
    for value in ("frame-ancestors", "frame-ancestors self", "frame-ancestors 'none' 'self'"):
        a = analyze_csp([value])
        assert a.frame_ancestors_invalid(), value


def test_upgrade_report_deprecated_unknown_duplicates_keywords():
    a = analyze_csp(["default-src 'self'; block-all-mixed-content; report-to /r; plugin-types x; "
                     "script-src self 'unsafe-inlin'; img-src 'none' 'self'; frame-ancestors ''; "
                     "; report-uri /r; report-uri /r2"])
    assert a.upgrade_insecure is False
    assert a.has_report is True
    assert ("block-all-mixed-content", "info") in a.deprecated_directives()
    assert ("plugin-types", "warn") in a.deprecated_directives()
    assert a.unknown_directives() == []
    assert a.duplicate_directives() == ["report-uri"] or "frame-ancestors" in a.duplicate_directives()
    assert any("self" in item for item in a.unquoted_keywords())
    assert any("'unsafe-inlin'" in item for item in a.unknown_keywords())
    assert "img-src" in a.none_with_others()
    assert a.empty_part_policies() >= 1


def test_malformed_and_obsolete():
    a = analyze_csp(["default-src 'self'"], obsolete_values=["default-src 'self'"])
    assert a.obsolete_headers == ["default-src 'self'"]
    bad = analyze_csp([" ; "])
    assert bad.present
    assert bad.malformed()


def test_unsafe_inline_style_and_script_attr():
    a = analyze_csp(["style-src 'unsafe-inline'; script-src 'self'; script-src-attr 'unsafe-inline'"])
    assert a.combined_permits_unsafe_inline_style()
    assert a.script_src_attr_unsafe_inline()

    b = analyze_csp(["style-src 'self' 'unsafe-inline' 'nonce-x'"])
    assert not b.combined_permits_unsafe_inline_style()


def test_strict_dynamic_without_nonce_and_insecure_host_and_data():
    a = analyze_csp(["script-src 'strict-dynamic' https:"])
    assert a.strict_dynamic_without_nonce()
    b = analyze_csp(["script-src http://cdn.test data:"])
    assert b.script_has_insecure_host()
    assert b.combined_allows_scheme("data")
    c = analyze_csp(["script-src 'unsafe-eval'"])
    assert c.combined_permits_unsafe_eval()
    assert not c.script_has_nonce_or_hash()


def test_csp_length_and_policy_types():
    a = analyze_csp(["default-src 'self'", "script-src 'self'"])
    assert a.length == len("default-src 'self'") + len("script-src 'self'")
    assert all(isinstance(p, Policy) for p in a.enforcing)
    assert isinstance(a, CSPAnalysis)
