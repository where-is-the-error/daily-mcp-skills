"""숨은 텍스트 — 보이지 않게 만든 글자.

숨김은 지우는 것이 아니다. `w:vanish` 는 화면에서 감추고, 흰색은 배경에 묻고,
1pt 는 읽을 수 없게 만든다. 셋 다 파일에는 그대로 있다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import rules
from .model import Finding
from .ooxml import RunProps, paragraphs, run_text, runs, walk, w
from .package import Package


@dataclass
class HiddenScan:
    vanish: int = 0
    spec_vanish: int = 0
    web_hidden: int = 0
    white: int = 0
    tiny: int = 0
    hidden_rows: int = 0
    in_header: int = 0
    samples: dict[str, list[str]] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return self.vanish + self.spec_vanish + self.web_hidden + self.white + self.tiny

    def as_dict(self) -> dict:
        return {
            "vanish": self.vanish,
            "spec_vanish": self.spec_vanish,
            "web_hidden": self.web_hidden,
            "white": self.white,
            "tiny": self.tiny,
            "hidden_rows": self.hidden_rows,
            "in_header": self.in_header,
            "total": self.total,
            "samples": {key: list(value) for key, value in self.samples.items()},
        }


def _remember(scan: HiddenScan, kind: str, text: str) -> None:
    bucket = scan.samples.setdefault(kind, [])
    cleaned = " ".join(text.split())
    if cleaned and cleaned not in bucket and len(bucket) < 3:
        bucket.append(cleaned[:40])


def scan(package: Package) -> HiddenScan:
    result = HiddenScan()
    parts = [package.main_part] + [name for name in package.names()
                                   if name.startswith(("word/header", "word/footer"))
                                   and name.endswith(".xml")]
    for part in parts:
        if not package.has(part):
            continue
        try:
            root = package.xml(part)
        except Exception:
            continue
        is_header = part != package.main_part
        for paragraph in paragraphs(root):
            for run in runs(paragraph):
                props = RunProps(run)
                text = run_text(run)
                if not text.strip():
                    continue
                if props.vanish:
                    result.vanish += 1
                    _remember(result, "vanish", text)
                    if is_header:
                        result.in_header += 1
                if props.spec_vanish:
                    result.spec_vanish += 1
                    _remember(result, "spec_vanish", text)
                if props.web_hidden:
                    result.web_hidden += 1
                if props.color == "FFFFFF":
                    result.white += 1
                    _remember(result, "white", text)
                if props.size_half_points and props.size_half_points <= 2:
                    result.tiny += 1
                    _remember(result, "tiny", text)
        for node in walk(root):
            if node.tag == w("tr"):
                trpr = node.find(w("trPr"))
                if trpr is not None and trpr.find(w("hidden")) is not None:
                    result.hidden_rows += 1
    return result


def report(package: Package, scan_result: HiddenScan | None = None
           ) -> tuple[list[Finding], HiddenScan]:
    scan_result = scan_result or scan(package)
    found: list[Finding] = []
    subject = package.path.name

    if scan_result.vanish:
        found.append(rules.finding(
            "hid-vanish", subject, f"숨은 텍스트 {scan_result.vanish}곳",
            " / ".join(scan_result.samples.get("vanish", [])[:2]),
        ))
    if scan_result.spec_vanish:
        found.append(rules.finding("hid-spec-vanish", subject,
                                   f"specVanish 표시 {scan_result.spec_vanish}곳"))
    if scan_result.hidden_rows:
        found.append(rules.finding("hid-row", subject,
                                   f"숨긴 표 행 {scan_result.hidden_rows}개"))
    if scan_result.web_hidden:
        found.append(rules.finding("hid-webhidden", subject,
                                   f"웹 보기에서 숨긴 내용 {scan_result.web_hidden}곳"))
    if scan_result.white:
        found.append(rules.finding(
            "hid-white-text", subject, f"흰색 글자 {scan_result.white}곳",
            " / ".join(scan_result.samples.get("white", [])[:2]),
        ))
    if scan_result.tiny:
        found.append(rules.finding(
            "hid-tiny-font", subject, f"1pt 이하 글자 {scan_result.tiny}곳",
            " / ".join(scan_result.samples.get("tiny", [])[:2]),
        ))
    if scan_result.in_header:
        found.append(rules.finding("hid-in-header", subject,
                                   f"머리글·바닥글의 숨은 텍스트 {scan_result.in_header}곳"))
    return found, scan_result
