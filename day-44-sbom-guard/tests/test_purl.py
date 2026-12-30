"""purl 파서 — 정본·정렬·오류 갈래."""

from __future__ import annotations

import pytest

from sbom_guard.errors import PurlError
from sbom_guard.purl import parse_purl


def test_basic_npm():
    p = parse_purl("pkg:npm/body-parser@1.19.0")
    assert (p.type, p.namespace, p.name, p.version) == ("npm", None, "body-parser", "1.19.0")
    assert p.qualifiers == {} and p.subpath is None
    assert p.canonical() == "pkg:npm/body-parser@1.19.0"


def test_scoped_npm_percent_decoded():
    p = parse_purl("pkg:npm/%40angular/animation@12.3.1")
    assert p.namespace == "@angular" and p.name == "animation"
    assert p.canonical() == "pkg:npm/%40angular/animation@12.3.1"


def test_upper_type_flagged_but_parsed():
    p = parse_purl("pkg:NPM/foo@1.0")
    assert p.type == "npm" and p.type_case_ok is False
    assert p.canonical() == "pkg:npm/foo@1.0"


def test_qualifiers_unsorted_and_canonical():
    p = parse_purl("pkg:deb/debian/curl@7.50.3-1?distro=jessie&arch=i386")
    assert p.qualifiers == {"arch": "i386", "distro": "jessie"}
    assert p.qualifier_order == ["distro", "arch"]
    assert p.qualifiers_sorted is False
    assert p.canonical() == "pkg:deb/debian/curl@7.50.3-1?arch=i386&distro=jessie"


def test_sorted_qualifiers_ok():
    p = parse_purl("pkg:deb/debian/curl@7.50.3-1?arch=i386&distro=jessie")
    assert p.qualifiers_sorted is True


def test_subpath_and_fragment():
    p = parse_purl("pkg:golang/google.golang.org/genproto#googleapis/api/annotations")
    assert p.subpath == "googleapis/api/annotations"
    assert p.canonical() == "pkg:golang/google.golang.org/genproto#googleapis/api/annotations"


def test_percent_encoded_version():
    p = parse_purl("pkg:generic/name@1.0%2Bbuild")
    assert p.version == "1.0+build"


@pytest.mark.parametrize("raw,kind", [
    ("http://example.com/x", "syntax"),
    ("pkg:npm", "name"),
    ("pkg:/name@1", "type"),
    ("pkg:npm/", "name"),
    ("pkg:npm/demo%ZZ@1.0", "encoding"),
    ("pkg:npm/demo@1.0?k=%2", "encoding"),
    ("pkg:npm/demo@1.0#../etc", "subpath"),
    ("pkg:npm/demo@1.0#a//b", "subpath"),
])
def test_bad_purls(raw, kind):
    with pytest.raises(PurlError) as ei:
        parse_purl(raw)
    assert ei.value.kind == kind


@pytest.mark.parametrize("raw", [
    "pkg:npm/demo@1.0?b=1&b=2",      # qualifier 중복
    "pkg:npm/demo@1.0?a=",           # 빈 값
    "pkg:npm/demo@1.0?=1",           # 빈 키
    "pkg:npm/demo@1.0?abc",          # = 없음
])
def test_bad_qualifiers(raw):
    with pytest.raises(PurlError) as ei:
        parse_purl(raw)
    assert ei.value.kind == "qualifier"


def test_space_in_purl_is_encoding_error():
    with pytest.raises(PurlError) as ei:
        parse_purl("pkg:npm/express 4.17.1")
    assert ei.value.kind == "encoding"


def test_dotdot_in_namespace():
    with pytest.raises(PurlError) as ei:
        parse_purl("pkg:generic/../x")
    assert ei.value.kind == "subpath"


def test_leading_trailing_space_rejected():
    with pytest.raises(PurlError):
        parse_purl(" pkg:npm/demo@1.0")


def test_differential_against_packageurl_python():
    """참고 구현(packageurl-python)과 정본 purl 필드가 같아야 한다 (설치돼 있을 때만)."""
    packageurl = pytest.importorskip("packageurl")
    samples = [
        "pkg:npm/body-parser@1.19.0",
        "pkg:npm/%40angular/animation@12.3.1",
        "pkg:golang/google.golang.org/genproto#googleapis/api/annotations",
        "pkg:deb/debian/curl@7.50.3-1?arch=i386&distro=jessie",
        "pkg:pypi/Django@1.11.1",
        "pkg:generic/name@1.0?b=2&a=1",
        "pkg:maven/org.apache.xmlgraphics/batik-anim@1.9.1?repository_url=repo.spring.io%2Frelease",
    ]
    for s in samples:
        ours = parse_purl(s)
        ref = packageurl.PackageURL.from_string(s)
        assert ours.type == ref.type
        assert ours.namespace == ref.namespace
        assert ours.version == ref.version
        assert ours.subpath == ref.subpath
        assert ours.qualifiers == dict(ref.qualifiers)
        assert ours.name.lower() == ref.name.lower()
