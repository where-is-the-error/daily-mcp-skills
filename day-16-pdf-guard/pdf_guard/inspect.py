"""PDF 를 열어 사실만 뽑는다.

읽는 것: 쪽 크기·회전, 글자(위치·크기·색·글꼴), 도형(채움·테두리), 이미지, 주석, 글꼴 포함 여부,
메타데이터·XMP, 첨부, 숨긴 레이어, 폼 값.

숨은 글자를 찾는 방법은 두 단계다.
1) 파일 안에서: 어두운 도형·주석·이미지의 사각형 안에 들어 있는 글자를 찾는다.
2) 화면에서: 그 사각형을 실제로 렌더해 픽셀이 평평한지 본다(std). 평평하면 그 글자는 화면에서
   보이지 않는다 — 파일에는 있으니 '가린 것이지 지운 것이 아니다'.

렌더는 후보가 있는 쪽만 한다. 판정은 하지 않는다.
"""

from __future__ import annotations

import os
from pathlib import Path

import pymupdf

from .model import (Annot, Char, DocFacts, FontInfo, HiddenText, ImageRef, PageFacts,
                    SecretHit, Shape, Span, mask, rect_contains_rect, union)
from .secrets import find_secrets

FLAT_STD = 3.0        # 렌더 패치의 표준편차가 이보다 작으면 '평평하다'
FLAT_UNIQUE = 8       # 고유 색이 이보다 적어도 평평하다
DARK_FILL = 0.30      # 채움 밝기(0=검정)가 이보다 어두우면 '덮는 도형' 후보
MIN_SHAPE_AREA = 40.0 # 점 제곱 — 이보다 작은 도형은 밑줄·점으로 본다
MIN_SHAPE_SIDE = 3.0  # 점 — 한 변이 이보다 짧으면 선으로 본다


class PasswordRequired(RuntimeError):
    """비밀번호가 걸린 PDF — 열어 볼 수 없다고 말한다."""


class NotAPdf(RuntimeError):
    pass


def _rect(value) -> tuple[float, float, float, float]:
    return (float(value[0]), float(value[1]), float(value[2]), float(value[3]))


def _color(value) -> tuple[float, float, float] | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        value = (float(value),) * 3
    try:
        parts = [float(v) for v in value]
    except (TypeError, ValueError):
        return None
    if len(parts) == 1:
        parts = parts * 3
    if len(parts) < 3:
        return None
    return (parts[0], parts[1], parts[2])


def _span_color(value: int) -> tuple[float, float, float]:
    return (((value >> 16) & 0xFF) / 255.0, ((value >> 8) & 0xFF) / 255.0, (value & 0xFF) / 255.0)


def _open(path: str | Path) -> pymupdf.Document:
    target = Path(path)
    if not target.exists():
        raise FileNotFoundError(f"파일이 없습니다: {target}")
    if target.suffix.lower() not in (".pdf", ".PDF".lower()) and not _looks_like_pdf(target):
        raise NotAPdf(f"PDF 가 아닙니다: {target.name}")
    try:
        doc = pymupdf.open(str(target))
    except Exception as exc:  # pymupdf raises its own errors
        raise NotAPdf(f"PDF 를 열 수 없습니다: {exc}") from exc
    if doc.needs_pass:
        doc.close()
        raise PasswordRequired("비밀번호가 걸린 PDF 입니다 — 열어 볼 수 없습니다")
    return doc


def _looks_like_pdf(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            return handle.read(5) == b"%PDF-"
    except OSError:
        return False


# ------------------------------------------------------------------ 글자·도형
def _chars(page, number: int) -> tuple[list[Char], list[Span]]:
    chars: list[Char] = []
    spans: list[Span] = []
    line_index = 0
    data = page.get_text("rawdict")
    for block in data.get("blocks", []):
        for line in block.get("lines", []):
            line_index += 1
            for span in line.get("spans", []):
                text = span.get("text", "")
                if text.strip():
                    spans.append(Span(number, text, _rect(span["bbox"]), float(span["size"]),
                                      int(span["color"]), span.get("font", "")))
                for ch in span.get("chars", []):
                    piece = ch.get("c", "")
                    if not piece:
                        continue
                    chars.append(Char(number, piece, _rect(ch["bbox"]), float(span["size"]),
                                      int(span["color"]), span.get("font", ""), line_index))
    return chars, spans


def _shapes(page, number: int) -> list[Shape]:
    out: list[Shape] = []
    for drawing in page.get_drawings():
        bbox = _rect(drawing["rect"])
        kind = drawing.get("type", "?")
        fill = _color(drawing.get("fill"))
        stroke = _color(drawing.get("color"))
        seqno = int(drawing.get("seqno", 0))
        if drawing.get("closePath") is False and kind == "s":
            fill = None
        out.append(Shape(number, bbox, fill, stroke, kind, seqno))
    return out


def _images(page, number: int) -> list[ImageRef]:
    masks: dict[int, bool] = {}
    try:
        for item in page.get_images(full=True):
            masks[int(item[0])] = bool(item[1])
    except Exception:
        pass
    out: list[ImageRef] = []
    for info in page.get_image_info(xrefs=True):
        xref = int(info.get("xref", 0))
        out.append(ImageRef(number, _rect(info["bbox"]), int(info.get("width", 0)),
                            int(info.get("height", 0)), xref, masks.get(xref, False)))
    return out


def _annots(page, number: int) -> list[Annot]:
    out: list[Annot] = []
    try:
        iterator = page.annots()
    except Exception:
        return out
    if iterator is None:
        return out
    for annot in iterator:
        try:
            kind = annot.type[1] if isinstance(annot.type, (tuple, list)) else str(annot.type)
        except Exception:
            kind = "Unknown"
        try:
            info = annot.info or {}
        except Exception:
            info = {}
        out.append(Annot(number, kind, _rect(annot.rect), _color(annot.colors.get("stroke")),
                         _color(annot.colors.get("fill")), info.get("title", ""),
                         info.get("content", "")))
    return out


def _fonts(doc: pymupdf.Document, page, number: int) -> list[FontInfo]:
    out: list[FontInfo] = []
    seen: set[tuple[int, str]] = set()
    try:
        entries = page.get_fonts(full=True)
    except Exception:
        return out
    for entry in entries:
        xref = int(entry[0])
        ext = str(entry[1])
        refname = str(entry[4])
        if (xref, refname) in seen:
            continue
        seen.add((xref, refname))
        embedded = False
        try:
            extracted = doc.extract_font(xref)
            embedded = bool(extracted and len(extracted) > 3 and extracted[3])
        except Exception:
            embedded = False
        if ext not in ("n/a", "Type1", "") and ext.lower() not in ("none",):
            embedded = embedded or ext.lower() in ("ttf", "otf", "cff", "cid", "type1c")
        out.append(FontInfo(number, xref, ext, str(entry[2]), str(entry[3]), refname,
                            str(entry[5]), embedded))
    return out


# ------------------------------------------------------------------ 화면 확인
def _render_gray(page, dpi: int):
    """쪽을 한 번 렌더해 PIL 흑백 이미지와 배율을 준다."""
    import numpy as np
    from PIL import Image

    pix = page.get_pixmap(dpi=dpi, alpha=False)
    image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    array = np.asarray(image).astype("float32").mean(axis=2)
    return array, dpi / 72.0


def _patch_stats(gray, scale: float, rect, *, inset_pt: float = 2.0) -> tuple[float, float, int]:
    import numpy as np

    x0 = int((rect[0] + inset_pt) * scale)
    y0 = int((rect[1] + inset_pt) * scale)
    x1 = int((rect[2] - inset_pt) * scale)
    y1 = int((rect[3] - inset_pt) * scale)
    height, width = gray.shape
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(width, x1), min(height, y1)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return (0.0, 0.0, 0)
    patch = gray[y0:y1, x0:x1]
    return (float(patch.std()), float(patch.mean()), int(len(np.unique(np.round(patch).astype("uint8")))))


def _flat(stats: tuple[float, float, int]) -> bool:
    std, _mean, unique = stats
    return std < FLAT_STD and unique <= FLAT_UNIQUE


def _text_in(chars: list[Char], rect) -> list[Char]:
    """글자 중심이 사각형 안에 있으면 그 사각형이 덮고 있다고 본다."""
    x0, y0, x1, y1 = rect
    out = []
    for char in chars:
        cx, cy = char.center
        if x0 - 0.2 <= cx <= x1 + 0.2 and y0 - 0.2 <= cy <= y1 + 0.2:
            out.append(char)
    return out


def _sample(chars: list[Char], limit: int = 48) -> str:
    return mask("".join(char.ch for char in chars)[:limit], keep=3)


def _dark_covers(shapes: list[Shape]) -> list[Shape]:
    out = []
    for shape in shapes:
        if not shape.fill or shape.fill_luma > DARK_FILL:
            continue
        width = shape.bbox[2] - shape.bbox[0]
        height = shape.bbox[3] - shape.bbox[1]
        if shape.area < MIN_SHAPE_AREA or min(width, height) < MIN_SHAPE_SIDE:
            continue
        out.append(shape)
    return out


def find_hidden(page, number: int, chars: list[Char], shapes: list[Shape],
                annots: list[Annot], images: list[ImageRef], dpi: int) -> list[HiddenText]:
    """덮인 글자 후보를 모으고, 그 자리를 렌더해 정말 안 보이는지 확인한다."""
    if not chars:
        return []
    candidates: list[tuple[str, tuple[float, float, float, float], str]] = []

    for shape in _dark_covers(shapes):
        if _text_in(chars, shape.bbox):
            r, g, b = shape.fill or (0, 0, 0)
            candidates.append(("box", shape.bbox, f"검은 도형 rgb({r * 255:.0f},{g * 255:.0f},{b * 255:.0f})"))

    for annot in annots:
        if annot.kind not in ("Square", "Highlight", "Ink", "Underline", "StrikeOut", "Stamp", "Redact", "Caret"):
            continue
        if not annot.dark:
            continue
        if _text_in(chars, annot.rect):
            candidates.append(("annot", annot.rect, f"{annot.kind} 주석"))

    for image in images:
        if image.has_mask:
            continue
        inside = _text_in(chars, image.bbox)
        if len(inside) >= 3:
            candidates.append(("image", image.bbox, "이미지"))

    # 흰 글자 — 배경 위에서 실제로 보이는지 렌더로 확인한다
    whites = [char for char in chars if char.white]
    if whites:
        for group in _group_by_line(whites):
            box = union([char.bbox for char in group])
            candidates.append(("white", box, "흰 글자"))

    if not candidates:
        return []

    gray, scale = _render_gray(page, dpi)
    out: list[HiddenText] = []
    for kind, rect, cover in candidates:
        inside = _text_in(chars, rect)
        if kind == "white":
            inside = [char for char in whites
                      if rect[0] - 0.5 <= char.center[0] <= rect[2] + 0.5
                      and rect[1] - 0.5 <= char.center[1] <= rect[3] + 0.5]
        if not inside:
            continue
        stats = _patch_stats(gray, scale, rect)
        out.append(HiddenText(kind, number, rect, len(inside), _sample(inside),
                              _flat(stats), round(stats[0], 2), round(stats[1], 1), cover))
    return _dedupe(out)


def _group_by_line(chars: list[Char]) -> list[list[Char]]:
    """같은 높이에 있는 흰 글자끼리 묶는다 (한 줄씩)."""
    groups: list[list[Char]] = []
    for char in sorted(chars, key=lambda c: (round((c.bbox[1] + c.bbox[3]) / 2 / 6), c.bbox[0])):
        key = round((char.bbox[1] + char.bbox[3]) / 2 / 6)
        for group in groups:
            first = group[0]
            if round((first.bbox[1] + first.bbox[3]) / 2 / 6) == key:
                group.append(char)
                break
        else:
            groups.append([char])
    return [group for group in groups if len(group) >= 2]


def _dedupe(items: list[HiddenText]) -> list[HiddenText]:
    """같은 자리를 두 번 세지 않는다 — 주석이 도형으로도 잡히는 경우가 있다."""
    priority = {"annot": 0, "box": 1, "image": 2, "white": 3}
    ordered = sorted(items, key=lambda item: (priority.get(item.kind, 9), -item.chars))
    kept: list[HiddenText] = []
    for item in ordered:
        area = max(1.0, (item.rect[2] - item.rect[0]) * (item.rect[3] - item.rect[1]))
        duplicate = False
        for other in kept:
            if other.page != item.page:
                continue
            x = max(0.0, min(item.rect[2], other.rect[2]) - max(item.rect[0], other.rect[0]))
            y = max(0.0, min(item.rect[3], other.rect[3]) - max(item.rect[1], other.rect[1]))
            overlap = x * y
            other_area = max(1.0, (other.rect[2] - other.rect[0]) * (other.rect[3] - other.rect[1]))
            if overlap / min(area, other_area) > 0.70:
                duplicate = True
                break
        if not duplicate:
            kept.append(item)
    return sorted(kept, key=lambda item: (item.page, item.rect[1], item.rect[0]))


# ------------------------------------------------------------------ 문서
def inspect(path: str | Path, *, dpi: int = 150, max_pages: int = 200,
            deep: bool = True, secrets: bool = True) -> DocFacts:
    target = Path(path)
    doc = _open(target)
    try:
        meta = {key: ("" if value in ("unspecified", None) else str(value))
                for key, value in (doc.metadata or {}).items()}
        try:
            xmp = doc.get_xml_metadata() or ""
        except Exception:
            xmp = ""
        attachments = list(doc.embfile_names() or [])
        try:
            ocgs = list((doc.get_ocgs() or {}).values())
        except Exception:
            ocgs = []
        facts = DocFacts(
            path=str(target),
            size_bytes=target.stat().st_size,
            version=meta.get("format", "") or f"PDF {doc.pdf_version() if hasattr(doc, 'pdf_version') else ''}".strip(),
            page_count=doc.page_count,
            pages_inspected=0,
            metadata=meta,
            xmp=xmp,
            encrypted=bool(doc.is_encrypted),
            permissions=int(doc.permissions),
            attachments=attachments,
            ocgs=ocgs,
            pages=[],
        )
        if doc.page_count > max_pages:
            facts.warnings.append(
                f"쪽이 {doc.page_count}개라 앞 {max_pages}쪽만 봤습니다 — 나머지는 판정하지 않습니다")
        for number in range(min(doc.page_count, max_pages)):
            page = doc[number]
            chars, spans = _chars(page, number + 1)
            shapes = _shapes(page, number + 1)
            images = _images(page, number + 1)
            annot_list = _annots(page, number + 1)
            fonts = _fonts(doc, page, number + 1)
            try:
                widgets = len(list(page.widgets() or []))
            except Exception:
                widgets = 0
            page_facts = PageFacts(number + 1, float(page.rect.width), float(page.rect.height),
                                   int(page.rotation or 0), chars, spans, shapes, images,
                                   annot_list, fonts, widgets)
            facts.pages.append(page_facts)
            if deep:
                facts.hidden.extend(find_hidden(page, number + 1, chars, shapes,
                                                annot_list, images, dpi))
            if secrets:
                for hit in find_secrets(page_facts):
                    facts.secrets.append(hit)
        facts.pages_inspected = len(facts.pages)
        return facts
    finally:
        doc.close()


def render_page(path: str | Path, page_number: int, *, dpi: int = 150,
                out_dir: str | Path | None = None) -> tuple[Path, int, int]:
    """한 쪽을 PNG 로 그린다 — 사람·모델이 눈으로 보게. 원본은 건드리지 않는다."""
    target = Path(path)
    doc = _open(target)
    try:
        if not 1 <= page_number <= doc.page_count:
            raise IndexError(f"쪽 번호는 1~{doc.page_count} 입니다 (받은 값 {page_number})")
        page = doc[page_number - 1]
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        folder = Path(out_dir) if out_dir else Path(os.environ.get("PDF_GUARD_RENDER_DIR", "pdf-renders"))
        folder.mkdir(parents=True, exist_ok=True)
        out = folder / f"{target.stem}-p{page_number:03d}-{dpi}dpi.png"
        pix.save(str(out))
        return out, pix.width, pix.height
    finally:
        doc.close()
