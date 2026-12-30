"""SPDX 2.2 / 2.3 JSON 문서 검사."""

from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import urlsplit

from .errors import PurlError
from .finding import Finding, make_finding
from .hashes import SPDX_CHECKSUM_ALGS, SPDX_WEAK, hex_problem
from .purl import parse_purl
from .sbom import SbomDoc
from .spdx_expr import parse_expression

SPDX_VERSIONS = {"SPDX-2.2", "SPDX-2.3"}
REL_TYPES = {
    "DESCRIBES", "DESCRIBED_BY", "CONTAINS", "CONTAINED_BY", "DEPENDS_ON", "DEPENDENCY_OF",
    "DEPENDENCY_MANIFEST_OF", "BUILD_DEPENDENCY_OF", "DEV_DEPENDENCY_OF", "OPTIONAL_DEPENDENCY_OF",
    "PROVIDED_DEPENDENCY_OF", "TEST_DEPENDENCY_OF", "RUNTIME_DEPENDENCY_OF", "EXAMPLE_OF",
    "GENERATES", "GENERATED_FROM", "ANCESTOR_OF", "DESCENDANT_OF", "VARIANT_OF",
    "DISTRIBUTION_ARTIFACT", "PATCH_FOR", "PATCH_APPLIED", "COPY_OF", "FILE_ADDED",
    "FILE_DELETED", "FILE_MODIFIED", "EXPANDED_FROM_ARCHIVE", "DYNAMIC_LINK", "STATIC_LINK",
    "DATA_FILE_OF", "TEST_CASE_OF", "BUILD_TOOL_OF", "DEV_TOOL_OF", "TEST_OF", "TEST_TOOL_OF",
    "DOCUMENTATION_OF", "OPTIONAL_COMPONENT_OF", "METAFILE_OF", "PACKAGE_OF", "AMENDS",
    "PREREQUISITE_FOR", "HAS_PREREQUISITE", "REQUIREMENT_DESCRIPTION_FOR", "SPECIFICATION_FOR",
    "OTHER",
}
_CREATOR_RE = re.compile(r"^(Tool|Organization|Person): .+")
_RFC3339_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_SPDXID_RE = re.compile(r"^SPDXRef-[A-Za-z0-9.\-]+$")
_SPECIAL = {"NONE", "NOASSERTION"}


class _Ctx:
    def __init__(self, doc: SbomDoc):
        self.doc = doc
        self.file = doc.file
        self.data = doc.data or {}
        self.out: list[Finding] = []

    def add(self, rule: str, message: str, path: str = "", target: str = ""):
        self.out.append(make_finding(rule, message, file=self.file, path=path, target=target))


def _license_field(ctx: _Ctx, path: str, value, *, noassertion_rule: bool, target: str):
    """licenseConcluded / licenseDeclared 한 칸 검사."""
    if not isinstance(value, str) or not value.strip():
        ctx.add("spdx-license-invalid", "라이선스 식이 비었다", path, target=target)
        return
    res = parse_expression(value)
    if res.noassertion:
        if noassertion_rule:
            ctx.add("spdx-license-noassertion", f"{value} — 라이선스를 확인하지 않았다", path, target=target)
        return
    if not res.valid:
        ctx.add("spdx-license-invalid", f"{value!r}: {res.error}", path, target=target)
        return
    for uid in res.unknown_ids:
        ctx.add("spdx-license-invalid", f"{value!r} 의 id {uid!r} 가 SPDX 목록에 없다", path, target=target)
    for dep in res.deprecated:
        ctx.add("spdx-license-deprecated", f"{value!r} 에 폐기된 id {dep!r}", path, target=target)
    for exc in res.unknown_exceptions:
        ctx.add("spdx-license-invalid", f"{value!r} 의 예외 {exc!r} 가 SPDX 예외 목록에 없다", path,
                target=target)


def lint_spdx(doc: SbomDoc) -> list[Finding]:
    ctx = _Ctx(doc)
    d = ctx.data
    for path, key in doc.duplicates:
        ctx.add("doc-duplicate-key", f"같은 객체에 키 {key!r} 가 두 번 있다 — 뒤 값이 앞 값을 덮는다", path)

    sv = d.get("spdxVersion")
    if sv not in SPDX_VERSIONS:
        ctx.add("spdx-version-unknown", f"spdxVersion {sv!r} — SPDX-2.2·SPDX-2.3 만 읽는다", "spdxVersion")
    doc_id = d.get("SPDXID")
    if not isinstance(doc_id, str) or not doc_id:
        ctx.add("spdx-id-missing", "문서 SPDXID 가 없다", "SPDXID")
    elif not _SPDXID_RE.match(doc_id):
        ctx.add("spdx-id-format", f"SPDXID {doc_id!r} 가 SPDXRef-… 형식이 아니다", "SPDXID")
    if d.get("dataLicense") != "CC0-1.0":
        ctx.add("spdx-datalicense-invalid", f"dataLicense {d.get('dataLicense')!r} — CC0-1.0 이어야 한다",
                "dataLicense")
    ns = d.get("documentNamespace")
    ns_ok = False
    if isinstance(ns, str) and ns:
        try:
            parts = urlsplit(ns)
            ns_ok = bool(parts.scheme) and ("#" not in ns) and not any(c.isspace() for c in ns)
        except ValueError:
            ns_ok = False
    if not ns_ok:
        ctx.add("spdx-namespace-invalid",
                f"documentNamespace {ns!r} 가 절대 URI 가 아니거나 # 을 포함한다", "documentNamespace")
    if not d.get("name"):
        ctx.add("spdx-name-missing", "문서 name 이 없다", "name")

    ci = d.get("creationInfo")
    if not isinstance(ci, dict):
        ctx.add("spdx-creation-info-missing", "creationInfo 가 없다", "creationInfo")
    else:
        created = ci.get("created")
        ok = isinstance(created, str) and bool(_RFC3339_UTC_RE.match(created))
        if ok:
            try:
                datetime.strptime(created, "%Y-%m-%dT%H:%M:%SZ")
            except ValueError:
                ok = False
        if not ok:
            ctx.add("spdx-created-invalid",
                    f"creationInfo.created {created!r} 가 RFC 3339 UTC(…Z) 시각이 아니다",
                    "creationInfo.created")
        creators = ci.get("creators")
        if not isinstance(creators, list) or not creators:
            ctx.add("spdx-creator-format", "creationInfo.creators 가 없다", "creationInfo.creators")
        else:
            for i, c in enumerate(creators):
                if not isinstance(c, str) or not _CREATOR_RE.match(c):
                    ctx.add("spdx-creator-format",
                            f"creator {c!r} 가 Tool:·Organization:·Person: 로 시작하지 않는다",
                            f"creationInfo.creators[{i}]")

    # SPDXID 모으기 — 문서·패키지·파일·스니펫
    ids: dict[str, list[str]] = {}
    if isinstance(doc_id, str) and doc_id:
        ids.setdefault(doc_id, []).append("SPDXID")

    def add_id(value, path: str, *, missing_rule: str | None = None, target: str = ""):
        if not isinstance(value, str) or not value:
            if missing_rule:
                ctx.add(missing_rule, "SPDXID 가 없다", path, target=target)
            return
        if not _SPDXID_RE.match(value):
            ctx.add("spdx-id-format", f"SPDXID {value!r} 가 SPDXRef-… 형식이 아니다", path, target=target)
        ids.setdefault(value, []).append(path)

    packages = d.get("packages")
    if isinstance(packages, list):
        for i, pkg in enumerate(packages):
            pp = f"packages[{i}]"
            if not isinstance(pkg, dict):
                continue
            name = pkg.get("name")
            target = str(name or "")
            add_id(pkg.get("SPDXID"), pp + ".SPDXID", missing_rule="spdx-id-missing", target=target)
            if not isinstance(name, str) or not name.strip():
                ctx.add("spdx-package-name-missing", "package name 이 없다", pp + ".name", target=target)
            if "downloadLocation" not in pkg:
                ctx.add("spdx-package-download-missing",
                        f"{target or pp} 에 downloadLocation 이 없다", pp + ".downloadLocation", target=target)
            if "licenseConcluded" not in pkg:
                ctx.add("spdx-license-concluded-missing",
                        f"{target or pp} 에 licenseConcluded 가 없다", pp + ".licenseConcluded", target=target)
            else:
                _license_field(ctx, pp + ".licenseConcluded", pkg.get("licenseConcluded"),
                               noassertion_rule=True, target=target)
            if "licenseDeclared" not in pkg:
                ctx.add("spdx-license-declared-missing",
                        f"{target or pp} 에 licenseDeclared 가 없다", pp + ".licenseDeclared", target=target)
            else:
                _license_field(ctx, pp + ".licenseDeclared", pkg.get("licenseDeclared"),
                               noassertion_rule=False, target=target)
            checksums = pkg.get("checksums")
            if isinstance(checksums, list):
                for j, cs in enumerate(checksums):
                    if not isinstance(cs, dict):
                        continue
                    alg = cs.get("algorithm")
                    val = cs.get("checksumValue")
                    if alg not in SPDX_CHECKSUM_ALGS:
                        ctx.add("spdx-checksum-invalid", f"checksum algorithm {alg!r} 가 사양 밖이다",
                                f"{pp}.checksums[{j}].algorithm", target=target)
                        continue
                    if alg in SPDX_WEAK:
                        ctx.add("spdx-checksum-weak", f"checksum 에 {alg} — 약한 해시",
                                f"{pp}.checksums[{j}].algorithm", target=target)
                    expected = SPDX_CHECKSUM_ALGS[alg]
                    if not isinstance(val, str) or val == "":
                        ctx.add("spdx-checksum-invalid", f"{alg} checksumValue 가 없다",
                                f"{pp}.checksums[{j}].checksumValue", target=target)
                        continue
                    problem, why = hex_problem(val, expected or len(val))
                    if problem == "nonhex" or (problem == "length" and expected):
                        ctx.add("spdx-checksum-invalid", f"{alg} checksumValue: {why}",
                                f"{pp}.checksums[{j}].checksumValue", target=target)
            ext = pkg.get("externalRefs")
            if isinstance(ext, list):
                for j, r in enumerate(ext):
                    if isinstance(r, dict) and r.get("referenceType") == "purl":
                        loc = r.get("referenceLocator")
                        if not isinstance(loc, str):
                            ctx.add("spdx-externalref-purl-invalid", "externalRefs purl 이 문자열이 아니다",
                                    f"{pp}.externalRefs[{j}].referenceLocator", target=target)
                        else:
                            try:
                                parse_purl(loc)
                            except PurlError as exc:
                                ctx.add("spdx-externalref-purl-invalid",
                                        f"externalRefs purl {loc!r}: {exc.message}",
                                        f"{pp}.externalRefs[{j}].referenceLocator", target=target)
    for key in ("files", "snippets"):
        lst = d.get(key)
        if isinstance(lst, list):
            for i, item in enumerate(lst):
                if isinstance(item, dict):
                    add_id(item.get("SPDXID"), f"{key}[{i}].SPDXID")

    for sid, paths in ids.items():
        if len(paths) > 1:
            ctx.add("spdx-id-duplicate", f"SPDXID {sid!r} 가 {len(paths)}곳에 있다: {', '.join(paths)}",
                    paths[1], target=sid)

    relationships = d.get("relationships")
    known_ids = set(ids)
    describes: list[str] = []
    if isinstance(relationships, list):
        seen_rel: set[tuple[str, str, str]] = set()
        for i, rel in enumerate(relationships):
            if not isinstance(rel, dict):
                continue
            rp = f"relationships[{i}]"
            rtype = rel.get("relationshipType")
            a = rel.get("spdxElementId")
            b = rel.get("relatedSpdxElement")
            if rtype not in REL_TYPES:
                ctx.add("spdx-relationship-type-unknown", f"relationshipType {rtype!r} 가 사양 밖이다",
                        rp + ".relationshipType")
            for field, val in (("spdxElementId", a), ("relatedSpdxElement", b)):
                if isinstance(val, str) and val not in known_ids and val not in _SPECIAL:
                    ctx.add("spdx-relationship-ref-unknown",
                            f"{val!r} 가 문서의 어떤 SPDXID 도 아니다", f"{rp}.{field}", target=str(val))
            key = (str(a), str(rtype), str(b))
            if key in seen_rel:
                ctx.add("spdx-relationship-duplicate", f"같은 relationship {key} 가 두 번 있다", rp)
            seen_rel.add(key)
            if rtype == "DESCRIBES" and isinstance(b, str):
                describes.append(b)
    legacy = d.get("documentDescribes")
    if isinstance(legacy, list):
        for x in legacy:
            if isinstance(x, str):
                describes.append(x)
    if not describes:
        ctx.add("spdx-describes-missing", "DESCRIBES 관계가 없다 — 이 문서가 무엇을 설명하는지 모른다",
                "relationships")
    elif len(set(describes)) > 1:
        ctx.add("spdx-describes-multiple", f"DESCRIBES 대상이 {len(set(describes))}개다", "relationships")
    return ctx.out
