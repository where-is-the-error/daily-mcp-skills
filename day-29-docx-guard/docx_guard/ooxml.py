"""OOXML 읽기 — 파트 하나를 문단·런·속성 단위로 훑는다.

주의할 점 두 가지.

* `mc:AlternateContent` 안에는 같은 내용이 `mc:Choice` 와 `mc:Fallback` 에 두 번 있다.
  둘 다 세면 글자와 그림이 두 배가 되므로 **Fallback 은 건너뛴다.**
* 지운 글자는 `w:delText` 다. 보이는 글자를 셀 때는 `w:t` 만 센다.
"""

from __future__ import annotations

from collections.abc import Iterator
from xml.etree import ElementTree as ET

from .package import NS, Package

W = "{" + NS["w"] + "}"
R = "{" + NS["r"] + "}"
A = "{" + NS["a"] + "}"
WP = "{" + NS["wp"] + "}"
MC = "{" + NS["mc"] + "}"
M = "{" + NS["m"] + "}"

FALLBACK = MC + "Fallback"
CHOICE = MC + "Choice"
TXBX = W + "txbxContent"

TEXT_PARTS_PREFIX = ("word/header", "word/footer", "word/footnotes", "word/endnotes")


def w(tag: str) -> str:
    return W + tag


def attr(el: ET.Element, name: str, default: str = "") -> str:
    """`w:` 네임스페이스 속성 값 (`w:val`)."""
    return el.get(W + name, default)


def rel_attr(el: ET.Element, name: str, default: str = "") -> str:
    """`r:` 네임스페이스 속성 값 (`r:id`, `r:embed`)."""
    return el.get(R + name, default)


def walk(el: ET.Element) -> Iterator[ET.Element]:
    """자손을 순서대로 — `mc:Fallback` 가지는 통째로 건너뛴다."""
    for child in el:
        if child.tag == FALLBACK:
            continue
        yield child
        yield from walk(child)


def walk_text(el: ET.Element) -> Iterator[ET.Element]:
    """글자를 셀 때 쓰는 순회 — Fallback 과 텍스트 상자 안쪽을 건너뛴다.

    텍스트 상자 안의 `w:p` 는 따로 문단으로 세므로, 그 글자가 바깥 런에서
    한 번 더 세어지면 같은 문장이 두 번 나온다.
    """
    for child in el:
        if child.tag in (FALLBACK, TXBX):
            continue
        yield child
        yield from walk_text(child)


def find_all(el: ET.Element, tag: str) -> list[ET.Element]:
    return [node for node in walk(el) if node.tag == w(tag)]


def paragraphs(body: ET.Element) -> Iterator[ET.Element]:
    for node in walk(body):
        if node.tag == w("p"):
            yield node


def runs(paragraph: ET.Element) -> Iterator[ET.Element]:
    for node in walk_text(paragraph):
        if node.tag == w("r"):
            yield node


def run_text(run: ET.Element) -> str:
    out: list[str] = []
    for node in walk_text(run):
        if node.tag == w("t"):
            out.append(node.text or "")
        elif node.tag == w("tab"):
            out.append("\t")
        elif node.tag in (w("br"), w("cr")):
            out.append("\n")
        elif node.tag == w("noBreakHyphen"):
            out.append("-")
    return "".join(out)


def paragraph_text(paragraph: ET.Element) -> str:
    return "".join(run_text(run) for run in runs(paragraph))


def paragraph_style(paragraph: ET.Element) -> str:
    ppr = paragraph.find(w("pPr"))
    if ppr is None:
        return ""
    style = ppr.find(w("pStyle"))
    return attr(style, "val") if style is not None else ""


class RunProps:
    """런 하나의 겉모습 — 숨김·색·크기."""

    __slots__ = ("vanish", "spec_vanish", "web_hidden", "color", "size_half_points", "bold")

    def __init__(self, run: ET.Element) -> None:
        rpr = run.find(w("rPr"))
        self.vanish = self.spec_vanish = self.web_hidden = self.bold = False
        self.color = ""
        self.size_half_points = 0
        if rpr is None:
            return
        self.vanish = rpr.find(w("vanish")) is not None
        self.spec_vanish = rpr.find(w("specVanish")) is not None
        self.web_hidden = rpr.find(w("webHidden")) is not None
        self.bold = rpr.find(w("b")) is not None
        color = rpr.find(w("color"))
        if color is not None:
            self.color = attr(color, "val").upper()
        size = rpr.find(w("sz"))
        if size is not None:
            try:
                self.size_half_points = int(attr(size, "val"))
            except ValueError:
                self.size_half_points = 0

    @property
    def white(self) -> bool:
        return self.color == "FFFFFF"


def body_parts(package: Package) -> list[str]:
    """본문과 그에 딸린 글 파트 — 문서 순서대로."""
    names = [package.main_part]
    for name in package.names():
        if name.startswith(TEXT_PARTS_PREFIX) and name.endswith(".xml"):
            names.append(name)
    return [name for name in names if package.has(name)]


def text_lines(package: Package, *, include_hidden: bool = True) -> list[tuple[str, str]]:
    """(파트, 문단 글자) 목록. 빈 문단은 뺀다."""
    out: list[tuple[str, str]] = []
    for part in body_parts(package):
        try:
            root = package.xml(part)
        except Exception:
            continue
        for paragraph in paragraphs(root):
            text = paragraph_text(paragraph)
            if not text.strip():
                continue
            if not include_hidden and _paragraph_hidden(paragraph):
                continue
            out.append((part, text))
    return out


def _paragraph_hidden(paragraph: ET.Element) -> bool:
    marks = [props.vanish or props.white for props in (RunProps(run) for run in runs(paragraph))]
    return bool(marks) and all(marks)


def visible_text(package: Package) -> str:
    return "\n".join(text for _, text in text_lines(package))


def tables(body: ET.Element) -> Iterator[ET.Element]:
    for node in walk(body):
        if node.tag == w("tbl"):
            yield node


def rows(table: ET.Element) -> Iterator[ET.Element]:
    for child in table:
        if child.tag == w("tr"):
            yield child


def cells(row: ET.Element) -> Iterator[ET.Element]:
    for child in row:
        if child.tag == w("tc"):
            yield child


def field_instructions(body: ET.Element) -> list[str]:
    """필드 안의 명령 문자열 — `w:instrText` 와 `w:fldSimple/@w:instr`."""
    out: list[str] = []
    for node in walk(body):
        if node.tag == w("instrText") and (node.text or "").strip():
            out.append(node.text or "")
        elif node.tag == w("fldSimple"):
            instr = node.get(w("instr"), "")
            if instr.strip():
                out.append(instr)
    return out


def hyperlink_targets(package: Package) -> list[tuple[str, str]]:
    """(링크 글자, 주소) — 본문의 w:hyperlink 를 관계에서 풀어 본다."""
    root = package.xml(package.main_part)
    rels = {rel.rid: rel for rel in package.rels_of(package.main_part)}
    out: list[tuple[str, str]] = []
    for node in walk(root):
        if node.tag != w("hyperlink"):
            continue
        rid = rel_attr(node, "id")
        text = "".join(run_text(run) for run in runs(node)).strip()
        rel = rels.get(rid)
        out.append((text, rel.target if rel else ""))
    return out
