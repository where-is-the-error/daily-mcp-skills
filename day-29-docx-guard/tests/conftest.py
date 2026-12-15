"""공통 픽스처 — DOCX 를 손으로 만들어 각 층을 따로 잰다.

`make_docx()` 는 필요한 파트만 넣은 최소 패키지를 만든다. 기본값은 '성한 빈 문서'라
테스트마다 **한 가지만** 얹어 그 층만 볼 수 있다.
"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

EXAMPLES = ROOT / "examples"
BEFORE = EXAMPLES / "before" / "application.docx"
AFTER = EXAMPLES / "after" / "application.docx"

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
DOC_CT = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'

NS = (
    f'xmlns:w="{W_NS}" xmlns:r="{R_NS}" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
    'xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml" '
    'xmlns:v="urn:schemas-microsoft-com:vml" '
    'xmlns:o="urn:schemas-microsoft-com:office:office" '
    'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"'
)

CT_OVERRIDE = {
    "word/document.xml": f"{DOC_CT}.main+xml",
    "word/header1.xml": f"{DOC_CT}.header+xml",
    "word/footer1.xml": f"{DOC_CT}.footer+xml",
    "word/footnotes.xml": f"{DOC_CT}.footnotes+xml",
    "word/endnotes.xml": f"{DOC_CT}.endnotes+xml",
    "word/comments.xml": f"{DOC_CT}.comments+xml",
    "word/commentsExtended.xml": f"{DOC_CT}.commentsExtended+xml",
    "word/settings.xml": f"{DOC_CT}.settings+xml",
    "word/styles.xml": f"{DOC_CT}.styles+xml",
    "word/numbering.xml": f"{DOC_CT}.numbering+xml",
    "docProps/core.xml": "application/vnd.openxmlformats-package.core-properties+xml",
    "docProps/app.xml": f"{DOC_CT}.extended-properties+xml",
    "docProps/custom.xml": f"{DOC_CT}.custom-properties+xml",
}


def document(body: str) -> str:
    return f"{DECl_SAFE}<w:document {NS}><w:body>{body}</w:body></w:document>"


DECl_SAFE = DECL


def paragraph(text: str, *, style: str = "", runs: str = "") -> str:
    ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    body = runs or f'<w:r><w:t xml:space="preserve">{text}</w:t></w:r>'
    return f"<w:p>{ppr}{body}</w:p>"


def run(text: str, props: str = "") -> str:
    rpr = f"<w:rPr>{props}</w:rPr>" if props else ""
    return f'<w:r>{rpr}<w:t xml:space="preserve">{text}</w:t></w:r>'


def content_types(parts: list[str], overrides: dict[str, str] | None = None) -> str:
    rows = [
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
        'relationships+xml"/>',
        '<Default Extension="xml" ContentType="application/xml"/>',
        '<Default Extension="jpg" ContentType="image/jpeg"/>',
        '<Default Extension="jpeg" ContentType="image/jpeg"/>',
        '<Default Extension="png" ContentType="image/png"/>',
        '<Default Extension="bin" ContentType="application/octet-stream"/>',
    ]
    extra = dict(overrides or {})
    for name in parts:
        if name in extra or name not in CT_OVERRIDE:
            continue
        rows.append(f'<Override PartName="/{name}" ContentType="{CT_OVERRIDE[name]}"/>')
    for name, ctype in extra.items():
        rows.append(f'<Override PartName="/{name}" ContentType="{ctype}"/>')
    return f'{DECL}<Types xmlns="{CT_NS}">' + "".join(rows) + "</Types>"


def relationships(rows: list[tuple[str, str, str, str]]) -> str:
    body = "".join(
        f'<Relationship Id="{rid}" Type="{rtype}" Target="{target}"'
        + (f' TargetMode="{mode}"' if mode else "") + "/>"
        for rid, rtype, target, mode in rows
    )
    return f'{DECL}<Relationships xmlns="{PKG_REL}">{body}</Relationships>'


def core_xml(**fields: str) -> str:
    inner = "".join(f"<{tag}>{value}</{tag}>" for tag, value in fields.items())
    return (
        f'{DECL}<cp:coreProperties '
        'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:dcterms="http://purl.org/dc/terms/" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        + inner + "</cp:coreProperties>"
    )


def app_xml(**fields: str) -> str:
    inner = "".join(f"<{tag}>{value}</{tag}>" for tag, value in fields.items())
    return (
        f'{DECL}<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/'
        'extended-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/'
        f'2006/docPropsVTypes">{inner}</Properties>'
    )


def comments_xml(rows: list[tuple[str, str, str, str, str]]) -> str:
    body = "".join(
        f'<w:comment w:id="{cid}" w:author="{author}" w:initials="{initials}" w:date="{date}">'
        f'<w:p w14:paraId="{para_id}"><w:r><w:t>{text}</w:t></w:r></w:p></w:comment>'
        for cid, author, initials, date, text, para_id in
        [(r[0], r[1], r[2], r[3], r[4], r[5] if len(r) > 5 else f"0000000{r[0]}") for r in rows]
    )
    return f"{DECL}<w:comments {NS}>{body}</w:comments>"


def make_docx(tmp_path: Path, body: str = "", *, name: str = "t.docx",
              parts: dict[str, str | bytes] | None = None,
              rels: list[tuple[str, str, str, str]] | None = None,
              ct_overrides: dict[str, str] | None = None) -> Path:
    """최소 DOCX 하나. `parts` 로 파트를 더하거나 덮어쓴다."""
    payload: dict[str, bytes] = {"word/document.xml": document(body).encode("utf-8")}
    for key, value in (parts or {}).items():
        payload[key] = value.encode("utf-8") if isinstance(value, str) else value

    root_rels = [("rId1", f"{REL}officeDocument", "word/document.xml", "")]
    if "docProps/core.xml" in payload:
        root_rels.append(("rId2", "http://schemas.openxmlformats.org/package/2006/"
                                  "relationships/metadata/core-properties",
                          "docProps/core.xml", ""))
    if "docProps/app.xml" in payload:
        root_rels.append(("rId3", f"{REL}extended-properties", "docProps/app.xml", ""))

    payload["_rels/.rels"] = relationships(root_rels).encode("utf-8")
    if rels is not None:
        payload["word/_rels/document.xml.rels"] = relationships(rels).encode("utf-8")
    names = [name for name in payload if name != "[Content_Types].xml"]
    payload["[Content_Types].xml"] = content_types(names, ct_overrides).encode("utf-8")

    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for part, data in payload.items():
            archive.writestr(part, data)
    return path


def read_part(path: Path, name: str) -> str:
    with zipfile.ZipFile(path) as archive:
        return archive.read(name).decode("utf-8")


def part_names(path: Path) -> set[str]:
    with zipfile.ZipFile(path) as archive:
        return set(archive.namelist())


@pytest.fixture(scope="session")
def before_path() -> Path:
    return BEFORE


@pytest.fixture(scope="session")
def after_path() -> Path:
    return AFTER


@pytest.fixture(scope="session")
def before_package():
    from docx_guard.package import load
    return load(BEFORE)


@pytest.fixture(scope="session")
def after_package():
    from docx_guard.package import load
    return load(AFTER)


@pytest.fixture(scope="session")
def before_audit():
    from docx_guard import bundle
    return bundle.audit_file(BEFORE)


@pytest.fixture(scope="session")
def after_audit():
    from docx_guard import bundle
    return bundle.audit_file(AFTER)


def rule_ids(findings) -> set[str]:
    return {finding.rule for finding in findings}
