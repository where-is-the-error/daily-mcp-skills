"""lint — 문서 하나를 읽어 규칙에 걸린 것을 모은다."""

from __future__ import annotations

from .finding import Finding, make_finding
from .lint_cdx import lint_cyclonedx
from .lint_spdx import lint_spdx
from .sbom import Bundle, SbomDoc


def lint_doc(doc: SbomDoc) -> list[Finding]:
    if doc.format == "cyclonedx":
        return lint_cyclonedx(doc)
    if doc.format == "spdx":
        return lint_spdx(doc)
    if doc.format == "invalid-json":
        return [make_finding("doc-json-invalid", f"JSON 을 읽지 못했다: {doc.error}", file=doc.file)]
    if doc.format == "spdx3":
        return [make_finding("doc-spdx3-unsupported",
                             "SPDX 3.x JSON-LD 는 이 도구가 읽지 않는다 — 2.2/2.3 JSON 으로 확인",
                             file=doc.file)]
    if doc.format == "cyclonedx-xml":
        return [make_finding("doc-format-unknown",
                             "CycloneDX XML 이다 — JSON(bom.json)만 판정한다. 변환한 JSON 을 주세요",
                             file=doc.file)]
    if doc.format == "spdx-tagvalue":
        return [make_finding("doc-format-unknown",
                             "SPDX tag-value 다 — JSON(.spdx.json)만 판정한다. JSON 으로 변환해 주세요",
                             file=doc.file)]
    return [make_finding("doc-format-unknown",
                         "CycloneDX·SPDX JSON 이 아니다 — 판정하지 않는다(확인 hold)",
                         file=doc.file)]


def lint_bundle(bundle: Bundle) -> list[Finding]:
    out: list[Finding] = []
    for doc in bundle.all_docs():
        out.extend(lint_doc(doc))
    return sorted(out, key=lambda f: f.sort_key())
