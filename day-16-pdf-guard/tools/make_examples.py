#!/usr/bin/env python3
"""예제 PDF 를 만든다 — 이름·번호는 전부 지어낸 값이다.

    python3 tools/make_examples.py

만드는 파일
  examples/contract-leak.pdf   가린 척한 계약서 (검은 상자·흰 글자·1pt 글자·주석·메타데이터·첨부·숨긴 레이어·스캔 쪽)
  examples/contract-clean.pdf  같은 문서를 진짜로 지운 판 (redact 적용 · 연락처까지 · 첨부 버림)
  examples/report-clean.pdf    아무 문제 없는 보고서 (거짓 양성 0 확인용)
  examples/scan-only.pdf       이미지만 있는 스캔본 (글자 0)
  examples/planted-12.pdf      13쪽에 비밀 하나씩 심은 대조군 (찾은 수 세기용)
"""

from __future__ import annotations

import io
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
FONT = pymupdf.Font("cjk")
PAGE = (595.28, 841.89)


def new_doc() -> pymupdf.Document:
    return pymupdf.open()


def page_of(doc: pymupdf.Document, width: float = PAGE[0], height: float = PAGE[1]):
    page = doc.new_page(width=width, height=height)
    page.insert_font(fontname="F0", fontbuffer=FONT.buffer)
    return page


def write(page, x: float, y: float, text: str, size: float = 10, color=(0, 0, 0), **kwargs):
    rgb = tuple(component / 255 for component in color) if any(c > 1 for c in color) else color
    page.insert_text((x, y), text, fontname="F0", fontsize=size, color=rgb, **kwargs)


def width_of(text: str, size: float) -> float:
    return FONT.text_length(text, fontsize=size)


def scan_image(text: str, size=(900, 1200)) -> bytes:
    image = Image.new("RGB", size, (250, 249, 245))
    draw = ImageDraw.Draw(image)
    for index in range(12):
        y = 120 + index * 70
        draw.line((90, y, size[0] - 90, y), fill=(120, 120, 120), width=2)
    draw.text((90, 40), text, fill=(30, 30, 30))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


# ------------------------------------------------------------------ 계약서
def contract_leak(path: Path) -> None:
    doc = new_doc()
    doc.set_metadata({
        "title": "근로 계약서 초안",
        "author": "홍길동",
        "subject": "검토용",
        "creator": "HWP 2022",
        "producer": "PDF Guard 예제",
    })
    page = page_of(doc)
    write(page, 72, 96, "근로 계약서", 22)
    write(page, 72, 130, "근로자와 사용자는 다음과 같이 근로계약을 체결한다.", 10, (60, 60, 60))

    lines = [
        ("성명", "홍길동"),
        ("주민등록번호", "900101-1234567"),
        ("연락처", "010-1234-5678"),
        ("이메일", "hong@example.com"),
        ("계약 기간", "2026-01-01 ~ 2026-12-31"),
        ("월 급여", "2,400,000원"),
    ]
    y = 190
    for label, value in lines:
        write(page, 72, y, f"{label}: {value}", 11)
        y += 30

    # 1) 주민등록번호 위에 검은 상자 — 가린 척
    rrn_line_y = 220
    value = "900101-1234567"
    start = 72 + width_of("주민등록번호: ", 11)
    box = pymupdf.Rect(start - 2, rrn_line_y - 12, start + width_of(value, 11) + 2, rrn_line_y + 4)
    page.draw_rect(box, color=None, fill=(0, 0, 0))

    # 2) 흰 글자 — 화면에는 안 보인다
    write(page, 72, 400, "내부검토용 — 외부 배포 금지", 12, (1, 1, 1))

    # 3) 1pt 글자 — 복사하면 읽힌다
    write(page, 72, 430, "S-2841 내부관리번호", 1)

    # 4) 검은 사각형 주석이 덮은 전화번호
    phone_rect = pymupdf.Rect(72, 233, 72 + 240, 250)
    annot = page.add_rect_annot(phone_rect)
    annot.set_colors(stroke=(0, 0, 0), fill=(0, 0, 0))
    annot.set_opacity(1.0)
    annot.update()

    # 5) 메모 주석
    note = page.add_text_annot((430, 300), "단가 다시 확인 — 대표님께 물어보기")
    note.set_info(title="홍길동", content="단가 다시 확인 — 대표님께 물어보기")
    note.update()

    # 6) 꺼 둔 레이어에 넣은 메모
    layer = doc.add_ocg("검토 메모", on=False)
    write(page, 72, 520, "검토 의견: 3조 문구 수정 필요", 9, oc=layer)

    # 7) 첨부파일
    doc.embfile_add("memo.txt", "내부 메모 — 대외비".encode("utf-8"))

    # 8) 두 번째 쪽은 스캔 이미지 + 다른 크기
    scan = page_of(doc, 700, 500)
    scan.insert_image(scan.rect, stream=scan_image("SCANNED SIGNATURE PAGE"))

    doc.subset_fonts()
    doc.save(str(path), garbage=4, deflate=True)
    doc.close()


def report_clean(path: Path) -> None:
    doc = new_doc()
    for number in (1, 2):
        page = page_of(doc)
        write(page, 72, 92, f"월간 보고서 {number}/2", 18)
        write(page, 72, 124, "2026년 12월 · 작성: 운영팀", 10, (80, 80, 80))
        y = 170
        for index in range(14):
            write(page, 72, y, f"{index + 1}. 이번 달 진행한 작업과 다음 달 계획을 정리했습니다. "
                               f"세부 내용은 첨부한 표를 확인해 주세요.", 10)
            y += 34
        write(page, 72, 780, f"- {number} -", 9, (120, 120, 120))
    doc.subset_fonts()
    doc.save(str(path), garbage=4, deflate=True)
    doc.close()


def scan_only(path: Path) -> None:
    doc = new_doc()
    for index in range(2):
        page = page_of(doc)
        page.insert_image(page.rect, stream=scan_image(f"SCAN {index + 1}"))
    doc.save(str(path), garbage=4, deflate=True)
    doc.close()


# ------------------------------------------------------------------ 심은 비밀 13
PLANTED = [
    ("hidden-box-text", "검은 상자 아래 주민등록번호"),
    ("white-text", "흰 글자"),
    ("tiny-text", "1pt 글자"),
    ("hidden-annot-text", "주석이 덮은 전화번호"),
    ("metadata-author", "메타데이터 작성자"),
    ("metadata-path", "메타데이터 경로"),
    ("metadata-draft", "제목의 초안 표시"),
    ("xmp-history", "XMP 편집 이력"),
    ("attachment", "첨부파일"),
    ("hidden-layer", "꺼 둔 레이어"),
    ("form-values", "채워진 폼"),
    ("secret-pattern", "가리지 않은 주민등록번호"),
    ("hidden-image-text", "이미지가 덮은 글자"),
]


def planted(path: Path) -> None:
    doc = new_doc()
    doc.set_metadata({"title": "대조군", "author": "홍길동", "creator": "PDF Guard 예제"})
    xmp = (
        "<x:xmpmeta xmlns:x='adobe:ns:meta/'><rdf:RDF "
        "xmlns:rdf='http://www.w3.org/1999/02/22-rdf-syntax-ns#'>"
        "<rdf:Description xmlns:xmpMM='http://ns.adobe.com/xap/1.0/mm/'>"
        "<xmpMM:History><rdf:Seq><rdf:li>2026-10-01 편집</rdf:li></rdf:Seq></xmpMM:History>"
        "</rdf:Description></rdf:RDF></x:xmpmeta>")
    doc.set_xml_metadata(xmp)

    for index, (rule_id, label) in enumerate(PLANTED, start=1):
        page = page_of(doc)
        write(page, 72, 90, f"대조군 {index}/13 — {label}", 16)
        write(page, 72, 120, "이 쪽에는 비밀 하나를 심었습니다.", 10, (80, 80, 80))

        if rule_id == "hidden-box-text":
            write(page, 72, 200, "주민등록번호: 900101-1234567", 12)
            start = 72 + width_of("주민등록번호: ", 12)
            page.draw_rect(pymupdf.Rect(start - 2, 188, start + width_of("900101-1234567", 12) + 2, 204),
                           color=None, fill=(0, 0, 0))
        elif rule_id == "white-text":
            write(page, 72, 200, "외부 배포 금지 — 내부검토용", 14, (1, 1, 1))
        elif rule_id == "tiny-text":
            write(page, 72, 200, "S-2841 내부관리번호", 1)
        elif rule_id == "hidden-annot-text":
            write(page, 72, 200, "연락처: 010-1234-5678", 12)
            annot = page.add_rect_annot(pymupdf.Rect(120, 188, 260, 204))
            annot.set_colors(stroke=(0, 0, 0), fill=(0, 0, 0))
            annot.set_opacity(1.0)
            annot.update()
        elif rule_id == "metadata-author":
            pass  # 위에서 이미 넣었다
        elif rule_id == "metadata-path":
            doc.set_metadata({**doc.metadata, "creator": r"C:\Users\hong\Desktop\계약서.hwp"})
        elif rule_id == "metadata-draft":
            doc.set_metadata({**doc.metadata, "title": "근로 계약서 초안 v3"})
        elif rule_id == "xmp-history":
            pass
        elif rule_id == "attachment":
            doc.embfile_add("memo.txt", "내부 메모".encode("utf-8"))
        elif rule_id == "hidden-layer":
            layer = doc.add_ocg("검토 메모", on=False)
            write(page, 72, 200, "검토 의견: 3조 수정", 9, oc=layer)
        elif rule_id == "form-values":
            widget = pymupdf.Widget()
            widget.field_name = "name"
            widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
            widget.rect = pymupdf.Rect(72, 190, 300, 220)
            widget.field_value = "홍길동"
            page.add_widget(widget)
        elif rule_id == "secret-pattern":
            write(page, 72, 200, "주민등록번호: 900101-1234567", 12)
        elif rule_id == "hidden-image-text":
            write(page, 120, 240, "IMAGECOVERED SECRET", 11)
            image = Image.new("RGB", (400, 120), (30, 30, 30))
            buffer = io.BytesIO()
            image.save(buffer, format="PNG")
            page.insert_image(pymupdf.Rect(110, 225, 510, 345), stream=buffer.getvalue())

    doc.subset_fonts()
    doc.save(str(path), garbage=4, deflate=True)
    doc.close()


def main() -> int:
    EXAMPLES.mkdir(exist_ok=True)
    contract_leak(EXAMPLES / "contract-leak.pdf")
    report_clean(EXAMPLES / "report-clean.pdf")
    scan_only(EXAMPLES / "scan-only.pdf")
    planted(EXAMPLES / "planted-12.pdf")

    from pdf_guard.inspect import inspect
    from pdf_guard.redact import apply_plan, plan

    facts = inspect(EXAMPLES / "contract-leak.pdf")
    result = apply_plan(EXAMPLES / "contract-leak.pdf",
                        plan(facts, include_contact=True),
                        EXAMPLES / "contract-clean.pdf")
    print(f"contract-clean.pdf — 지운 자리 {result.items}곳 · 사라진 글자 {result.removed_chars}자 "
          f"· 잃은 글자 {result.lost_chars}자 · 버린 첨부 {result.attachments_removed}개")
    from pdf_guard.rules import evaluate
    after = evaluate(result.after)
    print(f"  판정 {after.verdict} · 점수 {after.score} · 막음 {len(after.by_severity('block'))}"
          f" · 주의 {len(after.by_severity('warn'))} · 참고 {len(after.by_severity('info'))}")
    for name in ("contract-leak.pdf", "contract-clean.pdf", "report-clean.pdf", "scan-only.pdf", "planted-12.pdf"):
        path = EXAMPLES / name
        print(f"  {name:22} {(path.stat().st_size / 1024):7.1f}KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
