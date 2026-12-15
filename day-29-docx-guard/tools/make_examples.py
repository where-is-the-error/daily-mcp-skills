#!/usr/bin/env python3
"""예제 DOCX 2개를 직접 만든다 — `examples/before/application.docx` · `examples/after/application.docx`.

Word 로 만든 파일이 아니라 **XML 을 직접 쓴** 파일이다. 그래야 무엇이 들어 있는지
한 줄씩 통제할 수 있고, before → after 의 차이가 곧 '고친 것'이 된다.

    python3 tools/make_examples.py

두 파일은 같은 뼈대를 쓰고 `clean=True` 일 때만 기록·메모·숨김·개인정보·외부 참조를 뺀다.
"""

from __future__ import annotations

import io
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
DOC_CT = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

NAMESPACES = (
    f'xmlns:w="{W_NS}" xmlns:r="{R_NS}" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
    'xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml" '
    'xmlns:v="urn:schemas-microsoft-com:vml" '
    'xmlns:o="urn:schemas-microsoft-com:office:office" '
    'mc:Ignorable="w14 w15 wp14"'
)

DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'


def p(text: str, *, style: str = "", extra: str = "") -> str:
    ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    return (f'<w:p>{ppr}{extra}<w:r><w:t xml:space="preserve">{text}</w:t></w:r></w:p>')


def run(text: str, props: str = "", extra: str = "") -> str:
    rpr = f"<w:rPr>{props}</w:rPr>" if props else ""
    return f'<w:r>{rpr}{extra}<w:t xml:space="preserve">{text}</w:t></w:r>'


def drawing(alt: str | None) -> str:
    descr = f' descr="{alt}"' if alt else ""
    return (
        "<w:p><w:r><w:drawing>"
        '<wp:inline distT="0" distB="0" distL="0" distR="0">'
        '<wp:extent cx="914400" cy="914400"/>'
        f'<wp:docPr id="1" name="사진 1"{descr}/>'
        '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        "<pic:pic><pic:nvPicPr>"
        '<pic:cNvPr id="0" name="photo1.jpg"/><pic:cNvPicPr/>'
        "</pic:nvPicPr>"
        '<pic:blipFill><a:blip r:embed="rIdImg1"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
        '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="914400" cy="914400"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
        "</pic:pic></a:graphicData></a:graphic>"
        "</wp:inline></w:drawing></w:r></w:p>"
    )


def ole_object() -> str:
    return (
        "<w:p><w:r><w:object>"
        '<v:shape id="_x0000_i1025" type="#_x0000_t75" style="width:48pt;height:48pt">'
        '<v:imagedata r:id="rIdImg1" o:title=""/></v:shape>'
        '<o:OLEObject Type="Embed" ProgID="Package" ShapeID="_x0000_i1025" '
        'DrawAspect="Icon" ObjectID="_1" r:id="rIdOle"/>'
        "</w:object></w:r></w:p>"
    )


def table(clean: bool) -> str:
    header_props = "<w:trPr><w:tblHeader/></w:trPr>" if clean else ""
    hidden = "" if clean else "<w:trPr><w:hidden/></w:trPr>"
    secret = "" if clean else (
        f"<w:tr>{hidden}<w:tc>{p('비고')}</w:tc>"
        f"<w:tc>{p('최종 면접은 12/20, 다른 회사 결과와 비교')}</w:tc></w:tr>"
    )
    return (
        "<w:tbl><w:tblPr><w:tblBorders>"
        '<w:top w:val="single" w:sz="4" w:color="999999"/>'
        '<w:bottom w:val="single" w:sz="4" w:color="999999"/>'
        "</w:tblBorders></w:tblPr>"
        f"<w:tr>{header_props}<w:tc>{p('항목')}</w:tc><w:tc>{p('내용')}</w:tc></w:tr>"
        f"<w:tr><w:tc>{p('지원 직무')}</w:tc><w:tc>{p('백엔드 개발')}</w:tc></w:tr>"
        f"<w:tr><w:tc>{p('연락처')}</w:tc><w:tc>{p('010-3156-8044')}</w:tc></w:tr>"
        f"{secret}</w:tbl>"
    )


def document_xml(clean: bool) -> str:
    # 1) 제목 — 고친본은 제목 스타일을 쓴다
    head = p("지원서", style="Heading1") if clean else p("지원서")

    # 2) 지원 동기 — 고치기 전에는 지운 문장과 넣은 문장이 기록으로 남아 있다
    if clean:
        motive = (
            "<w:p>" + run("저는 ") + run("성실하고") + run(" 꼼꼼한 개발자입니다.") + "</w:p>"
        )
    else:
        motive = (
            "<w:p>" + run("저는 ")
            + '<w:del w:id="101" w:author="김병권" w:date="2026-12-14T10:12:00Z">'
            + run("게으르지만", extra="")
            + "</w:del>"
            + '<w:ins w:id="102" w:author="김병권" w:date="2026-12-14T10:13:00Z">'
            + run("성실하고")
            + "</w:ins>"
            + run(" 꼼꼼한 개발자입니다.")
            + "</w:p>"
        )
        # run() 은 w:t 를 쓰므로 지운 글자는 delText 로 바꿔 준다
        motive = motive.replace(
            "<w:r><w:t xml:space=\"preserve\">게으르지만</w:t></w:r>",
            "<w:r><w:delText xml:space=\"preserve\">게으르지만</w:delText></w:r>",
        )

    # 3) 서식 변경 기록 + 메모가 붙은 문단
    if clean:
        memo = "<w:p>" + run("팀 프로젝트에서 결제 모듈을 맡았습니다.") + "</w:p>"
    else:
        memo = (
            "<w:p>"
            '<w:commentRangeStart w:id="0"/>'
            + run("팀 프로젝트에서 결제 모듈을 맡았습니다.",
                  props='<w:rPrChange w:id="110" w:author="김병권" '
                        'w:date="2026-12-14T10:18:00Z"><w:rPr><w:b/></w:rPr></w:rPrChange>')
            + '<w:commentRangeEnd w:id="0"/>'
            + '<w:r><w:commentReference w:id="0"/></w:r>'
            + "</w:p>"
        )

    # 4) 숨은 텍스트 · 흰 글자 · 1pt 글자
    blockers = "" if clean else (
        "<w:p>" + run("주민등록번호 900101-1234567", props="<w:vanish/>") + "</w:p>"
        + "<w:p>" + run("2차 면접은 12월 20일로 조정", props="<w:vanish/>") + "</w:p>"
        + "<w:p>" + run("다른 회사에도 지원했다", props='<w:color w:val="FFFFFF"/>') + "</w:p>"
        + "<w:p>" + run("연봉 협상 여지는 4200까지", props='<w:sz w:val="2"/>') + "</w:p>"
    )

    # 5) 링크 · 필드
    if clean:
        links = (
            '<w:p><w:hyperlink r:id="rIdLink1">'
            + run("포트폴리오 보기")
            + "</w:hyperlink></w:p>"
            "<w:p>" + run("자기소개서는 파일에 함께 들어 있습니다.") + "</w:p>"
        )
    else:
        links = (
            '<w:p><w:hyperlink r:id="rIdLink1">' + run("여기") + "</w:hyperlink></w:p>"
            '<w:p><w:fldSimple w:instr=" INCLUDETEXT &quot;C:\\\\Users\\\\kbg\\\\Documents\\\\자기소개서.docx&quot; \\* MERGEFORMAT ">'
            "<w:r><w:t>자기소개서</w:t></w:r>"
            "</w:fldSimple></w:p>"
            '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
            '<w:r><w:instrText xml:space="preserve"> DDEAUTO Excel Sheet1 </w:instrText></w:r>'
            '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
            "<w:r><w:t>표 값</w:t></w:r>"
            '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
        )

    body = head + motive + memo + blockers + links
    if clean:
        body += drawing("지원자 증명사진")
    else:
        body += drawing(None) + ole_object()
    body += table(clean)
    body += (
        "<w:sectPr><w:pgSz w:w=\"11906\" w:h=\"16838\"/>"
        '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" '
        'w:header="720" w:footer="720" w:gutter="0"/></w:sectPr>'
    )
    return f"{DECL}<w:document {NAMESPACES}><w:body>{body}</w:body></w:document>"


def header_xml(clean: bool) -> str:
    text = "지원서 · 백엔드 개발" if clean else "지원서 · 초안 (검토용)"
    return f"{DECL}<w:hdr {NAMESPACES}><w:p>{run(text)}</w:p></w:hdr>"


def header_dirty_xml() -> str:
    return (
        f"{DECL}<w:hdr {NAMESPACES}>"
        "<w:p>" + run("메모: 서류는 12/19까지 제출", props="<w:vanish/>") + "</w:p>"
        "</w:hdr>"
    )


def comments_xml() -> str:
    return (
        f"{DECL}<w:comments {NAMESPACES}>"
        '<w:comment w:id="0" w:author="김병권" w:initials="KBG" w:date="2026-12-14T10:20:00Z">'
        '<w:p w14:paraId="1A2B3C4D"><w:r><w:t>면접 때 물어볼 것 — 연락은 010-3156-8044</w:t></w:r></w:p>'
        '<w:p w14:paraId="1A2B3C4E"><w:r><w:t>결제 모듈은 2학기 때 한 것</w:t></w:r></w:p>'
        "</w:comment>"
        '<w:comment w:id="1" w:author="박서준" w:initials="PSJ" w:date="2026-12-14T11:05:00Z">'
        '<w:p w14:paraId="1A2B3C4F"><w:r><w:t>이 문장은 빼는 게 좋겠습니다. '
        "다른 회사 지원 이야기가 들어 있습니다.</w:t></w:r></w:p>"
        "</w:comment>"
        "</w:comments>"
    )


def comments_extended_xml() -> str:
    return (
        f'{DECL}<w15:commentsEx xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml" '
        'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml">'
        '<w15:commentEx w15:paraId="1A2B3C4F" w15:done="0"/>'
        "</w15:commentsEx>"
    )


def settings_xml(clean: bool) -> str:
    if clean:
        return (
            f"{DECL}<w:settings {NAMESPACES}>"
            '<w:themeFontLang w:val="ko-KR"/>'
            '<w:defaultTabStop w:val="720"/>'
            "</w:settings>"
        )
    return (
        f"{DECL}<w:settings {NAMESPACES}>"
        "<w:trackChanges/>"
        '<w:revisionView w:markup="false"/>'
        '<w:docVars><w:docVar w:name="고객사" w:val="한빛소프트"/></w:docVars>'
        '<w:attachedTemplate r:id="rIdTpl"/>'
        '<w:rsids>'
        '<w:rsidRoot w:val="00A12B34"/>'
        '<w:rsid w:val="00C34D56"/><w:rsid w:val="00D45E67"/>'
        '<w:rsid w:val="00E56F78"/><w:rsid w:val="00F6789A"/>'
        '<w:rsid w:val="001789AB"/><w:rsid w:val="00289ABC"/>'
        "</w:rsids>"
        "</w:settings>"
    )


def styles_xml(clean: bool) -> str:
    lang = "<w:lang w:val=\"ko-KR\"/>" if clean else ""
    return (
        f"{DECL}<w:styles {NAMESPACES}>"
        f"<w:docDefaults><w:rPrDefault><w:rPr>{lang}</w:rPr></w:rPrDefault></w:docDefaults>"
        '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/>'
        '<w:pPr><w:outlineLvl w:val="0"/></w:pPr>'
        '<w:rPr><w:b/><w:sz w:val="36"/></w:rPr></w:style>'
        "</w:styles>"
    )


def core_xml(clean: bool) -> str:
    if clean:
        return (
            f'{DECL}<cp:coreProperties '
            f'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" '
            'xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            "<dc:title>지원서 — 백엔드 개발</dc:title>"
            "<cp:revision>1</cp:revision>"
            "</cp:coreProperties>"
        )
    return (
        f'{DECL}<cp:coreProperties '
        f'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:dcterms="http://purl.org/dc/terms/" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        "<dc:title>Document1</dc:title>"
        "<dc:subject>지원서 초안</dc:subject>"
        "<dc:creator>김병권</dc:creator>"
        "<cp:keywords>내부검토; 한빛소프트</cp:keywords>"
        "<cp:lastModifiedBy>김병권</cp:lastModifiedBy>"
        "<cp:revision>12</cp:revision>"
        '<dcterms:created xsi:type="dcterms:W3CDTF">2026-12-11T02:10:00Z</dcterms:created>'
        '<dcterms:modified xsi:type="dcterms:W3CDTF">2026-12-14T11:20:00Z</dcterms:modified>'
        "</cp:coreProperties>"
    )


def app_xml(clean: bool) -> str:
    if clean:
        return (
            f'{DECL}<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/'
            'extended-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/'
            '2006/docPropsVTypes"><DocSecurity>0</DocSecurity><ScaleCrop>false</ScaleCrop>'
            "<Company></Company><LinksUpToDate>false</LinksUpToDate><SharedDoc>false</SharedDoc>"
            "<HyperlinksChanged>false</HyperlinksChanged><AppVersion>16.0000</AppVersion>"
            "</Properties>"
        )
    return (
        f'{DECL}<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/'
        'extended-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/'
        '2006/docPropsVTypes">'
        "<Template>C:\\Users\\kbg\\AppData\\Roaming\\Microsoft\\Templates\\이력서.dotx</Template>"
        "<TotalTime>145</TotalTime><Pages>2</Pages><Words>318</Words>"
        "<Application>Microsoft Office Word</Application>"
        "<DocSecurity>0</DocSecurity><ScaleCrop>false</ScaleCrop>"
        "<Company>한빛소프트</Company><Manager>박서준</Manager>"
        "<LinksUpToDate>false</LinksUpToDate><SharedDoc>false</SharedDoc>"
        "<HyperlinksChanged>false</HyperlinksChanged><AppVersion>16.0000</AppVersion>"
        "</Properties>"
    )


def custom_xml() -> str:
    return (
        f'{DECL}<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/'
        'custom-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/'
        'docPropsVTypes">'
        '<property fmtid="{D5CDD505-2E9C-101B-9397-08002B2CF9AE}" pid="2" name="고객코드">'
        "<vt:lpwstr>A-1029</vt:lpwstr></property>"
        '<property fmtid="{D5CDD505-2E9C-101B-9397-08002B2CF9AE}" pid="3" name="내부담당">'
        "<vt:lpwstr>박서준</vt:lpwstr></property>"
        "</Properties>"
    )


def content_types(clean: bool) -> str:
    overrides = [
        ("/word/document.xml", f"{DOC_CT}.main+xml"),
        ("/word/header1.xml", f"{DOC_CT}.header+xml"),
        ("/word/settings.xml", f"{DOC_CT}.settings+xml"),
        ("/word/styles.xml", f"{DOC_CT}.styles+xml"),
        ("/docProps/core.xml", "application/vnd.openxmlformats-package.core-properties+xml"),
        ("/docProps/app.xml", f"{DOC_CT}.extended-properties+xml"),
    ]
    if not clean:
        overrides += [
            ("/word/comments.xml", f"{DOC_CT}.comments+xml"),
            ("/word/commentsExtended.xml", f"{DOC_CT}.commentsExtended+xml"),
            ("/docProps/custom.xml", f"{DOC_CT}.custom-properties+xml"),
        ]
    parts = [
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
        'relationships+xml"/>',
        '<Default Extension="xml" ContentType="application/xml"/>',
        '<Default Extension="jpg" ContentType="image/jpeg"/>',
        '<Default Extension="jpeg" ContentType="image/jpeg"/>',
        '<Default Extension="bin" ContentType="application/vnd.openxmlformats-officedocument.'
        'oleObject"/>',
    ]
    parts += [f'<Override PartName="{name}" ContentType="{ctype}"/>' for name, ctype in overrides]
    return f'{DECL}<Types xmlns="{CT_NS}">' + "".join(parts) + "</Types>"


def root_rels(clean: bool) -> str:
    rels = [
        ('rId1', f"{REL}officeDocument", "word/document.xml", ""),
        ("rId2", f"{REL}metadata/core-properties" if False else
         "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties",
         "docProps/core.xml", ""),
        ("rId3", f"{REL}extended-properties", "docProps/app.xml", ""),
    ]
    if not clean:
        rels += [
            ("rId4", f"{REL}custom-properties", "docProps/custom.xml", ""),
            ("rId5", f"{REL}thumbnail", "docProps/thumbnail.jpeg", ""),
        ]
    body = "".join(
        f'<Relationship Id="{rid}" Type="{rtype}" Target="{target}"'
        + (f' TargetMode="{mode}"' if mode else "") + "/>"
        for rid, rtype, target, mode in rels
    )
    return f'{DECL}<Relationships xmlns="{PKG_REL}">{body}</Relationships>'


def document_rels(clean: bool) -> str:
    rels = [
        ("rIdImg1", f"{REL}image", "media/photo1.jpg", ""),
        ("rIdHdr", f"{REL}header", "header1.xml", ""),
        ("rIdLink1", f"{REL}hyperlink",
         "https://github.com/where-is-the-error" if clean
         else "file:///C:/Users/kbg/Desktop/%ED%8F%AC%ED%8A%B8%ED%8F%B4%EB%A6%AC%EC%98%A4.docx",
         "External"),
    ]
    if not clean:
        rels += [
            ("rIdTpl", f"{REL}attachedTemplate",
             "C:\\Users\\kbg\\AppData\\Roaming\\Microsoft\\Templates\\이력서.dotx", "External"),
            ("rIdCmt", f"{REL}comments", "comments.xml", ""),
            ("rIdCmtExt", f"{REL}commentsExtended", "commentsExtended.xml", ""),
            ("rIdOle", f"{REL}oleObject", "embeddings/oleObject1.bin", ""),
        ]
    body = "".join(
        f'<Relationship Id="{rid}" Type="{rtype}" Target="{target}"'
        + (f' TargetMode="{mode}"' if mode else "") + "/>"
        for rid, rtype, target, mode in rels
    )
    return f'{DECL}<Relationships xmlns="{PKG_REL}">{body}</Relationships>'


def settings_rels(clean: bool) -> str:
    if clean:
        return f'{DECL}<Relationships xmlns="{PKG_REL}"></Relationships>'
    body = (f'<Relationship Id="rIdTpl" Type="{REL}attachedTemplate" '
            'Target="C:\\Users\\kbg\\AppData\\Roaming\\Microsoft\\Templates\\이력서.dotx" '
            'TargetMode="External"/>')
    return f'{DECL}<Relationships xmlns="{PKG_REL}">{body}</Relationships>'


def photo_bytes() -> bytes:
    try:
        from PIL import Image
    except Exception:  # pragma: no cover - Pillow 가 없으면 고정 바이트
        return bytes.fromhex(
            "ffd8ffe000104a46494600010100000100010000ffdb004300"
            + "10" * 64
            + "ffd9"
        )
    image = Image.new("RGB", (64, 64), (58, 72, 92))
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=70)
    return buffer.getvalue()


def photo_with_exif() -> bytes:
    """APP1 Exif 세그먼트를 붙인 JPEG — 촬영 정보가 남은 사진."""
    base = photo_bytes()
    tiff = b"MM\x00*\x00\x00\x00\x08\x00\x00"        # 빅엔디언, IFD0 0개
    payload = b"Exif\x00\x00" + tiff
    app1 = b"\xff\xe1" + (len(payload) + 2).to_bytes(2, "big") + payload
    return base[:2] + app1 + base[2:]


def thumbnail_bytes() -> bytes:
    return photo_bytes()


def build(clean: bool, out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    parts: dict[str, bytes] = {
        "[Content_Types].xml": content_types(clean).encode("utf-8"),
        "_rels/.rels": root_rels(clean).encode("utf-8"),
        "word/document.xml": document_xml(clean).encode("utf-8"),
        "word/_rels/document.xml.rels": document_rels(clean).encode("utf-8"),
        "word/header1.xml": (header_xml(clean) if clean else header_dirty_xml()).encode("utf-8"),
        "word/_rels/header1.xml.rels": (
            f'{DECL}<Relationships xmlns="{PKG_REL}"></Relationships>'
        ).encode("utf-8"),
        "word/settings.xml": settings_xml(clean).encode("utf-8"),
        "word/_rels/settings.xml.rels": settings_rels(clean).encode("utf-8"),
        "word/styles.xml": styles_xml(clean).encode("utf-8"),
        "docProps/core.xml": core_xml(clean).encode("utf-8"),
        "docProps/app.xml": app_xml(clean).encode("utf-8"),
        "word/media/photo1.jpg": photo_bytes() if clean else photo_with_exif(),
    }
    if not clean:
        parts["word/comments.xml"] = comments_xml().encode("utf-8")
        parts["word/commentsExtended.xml"] = comments_extended_xml().encode("utf-8")
        parts["word/_rels/comments.xml.rels"] = (
            f'{DECL}<Relationships xmlns="{PKG_REL}"></Relationships>'
        ).encode("utf-8")
        parts["docProps/custom.xml"] = custom_xml().encode("utf-8")
        parts["docProps/thumbnail.jpeg"] = thumbnail_bytes()
        parts["word/embeddings/oleObject1.bin"] = b"\xd0\xcf\x11\xe0" + b"\x00" * 480
        parts["word/media/김병권_증명사진.jpg"] = photo_bytes()

    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, payload in parts.items():
            archive.writestr(name, payload)
    return out


def main() -> int:
    before = build(False, ROOT / "examples" / "before" / "application.docx")
    after = build(True, ROOT / "examples" / "after" / "application.docx")
    print(before)
    print(after)

    from docx_guard import bundle, report

    for path in (before, after):
        audit = bundle.audit_file(path)
        print(f"--- {path.name} {audit.score}/100 {audit.verdict} {audit.counts()}")
        print(report.render_findings(audit.findings, limit=40))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
