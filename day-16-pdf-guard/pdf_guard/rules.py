"""규칙 41종 — 노출 · 전달 · 읽기 · 확인.

모든 규칙은 `fine_when`(문제가 아닌 때)을 함께 적는다. 이 파일은 재기만 하고, 고치는 일은
`redact.py` 가 따로 한다. 확인(group='확인') 규칙은 지운 뒤에만 돈다.

규칙 하나는 점수에서 한 번만 깎는다 — 같은 규칙이 100쪽에서 걸려도 감점은 한 번이다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Iterable, Sequence

from .model import DocFacts, HiddenText, mm, union

BLOCK = "block"
WARN = "warn"
INFO = "info"
SEVERITY_LABEL = {BLOCK: "막음", WARN: "주의", INFO: "참고"}
SEVERITY_ORDER = {BLOCK: 0, WARN: 1, INFO: 2}
PENALTY = {BLOCK: 25, WARN: 8, INFO: 2}

GROUPS = ("노출", "전달", "읽기", "확인")

BASE14 = ("helvetica", "times", "courier", "symbol", "zapfdingbats", "arial", "couriernew",
          "timesnewroman")


@dataclass(frozen=True)
class RuleInfo:
    id: str
    title: str
    severity: str
    group: str
    checks: str
    fine_when: str


@dataclass(frozen=True)
class Finding:
    rule_id: str
    severity: str
    page: int
    message: str
    detail: str = ""
    fix: str = ""

    @property
    def label(self) -> str:
        return SEVERITY_LABEL[self.severity]

    @property
    def where(self) -> str:
        return f"{self.page}쪽" if self.page else "파일"


@dataclass
class Options:
    max_file_mb: float = 20.0
    near_file_mb: float = 10.0
    max_pages: int = 100
    body_pt: float = 6.0
    tiny_pt: float = 2.0
    min_dpi: float = 120.0
    margin_mm: float = 5.0
    dense_chars: int = 3000
    light_luma: float = 0.80
    overlap_ratio: float = 0.30


@dataclass
class Report:
    score: int
    verdict: str
    findings: list[Finding]
    rules_checked: int
    stats: dict[str, object] = field(default_factory=dict)

    def by_severity(self, severity: str) -> list[Finding]:
        return [finding for finding in self.findings if finding.severity == severity]

    @property
    def blocked(self) -> bool:
        return any(finding.severity == BLOCK for finding in self.findings)


RULES: dict[str, RuleInfo] = {}
_CHECKS: dict[str, Callable[[DocFacts, Options], Iterable[Finding]]] = {}


def rule(rule_id: str, title: str, severity: str, group: str, checks: str, fine_when: str):
    def register(fn: Callable[[DocFacts, Options], Iterable[Finding]]):
        RULES[rule_id] = RuleInfo(rule_id, title, severity, group, checks, fine_when)
        _CHECKS[rule_id] = fn
        return fn
    return register


def _at(rule_id: str, page: int, message: str, detail: str = "", fix: str = "") -> Finding:
    return Finding(rule_id, RULES[rule_id].severity, page, message, detail, fix)


def _rect_text(rect) -> str:
    return f"({rect[0]:.0f},{rect[1]:.0f})–({rect[2]:.0f},{rect[3]:.0f})pt"


def _hidden(facts: DocFacts, kind: str | tuple[str, ...], flat_only: bool = True) -> list[HiddenText]:
    kinds = (kind,) if isinstance(kind, str) else kind
    return [item for item in facts.hidden
            if item.kind in kinds and (item.flat or not flat_only)]


# ---------------------------------------------------------------- 노출
@rule("hidden-box-text", "검은 도형 아래 글자가 남음", BLOCK, "노출",
      "어두운 채움 도형 안에 들어 있는 글자 수와, 그 자리를 렌더한 픽셀의 평평함",
      "도형이 글자를 덮지 않았다면(렌더에서 글자 대비가 보이면) 문제가 아니다. "
      "글자가 없는 도형(막대·아이콘)도 해당 없음.")
def hidden_box(facts: DocFacts, options: Options) -> Iterable[Finding]:
    for item in _hidden(facts, "box"):
        yield _at("hidden-box-text", item.page,
                  f"가린 상자 안에 글자 {item.chars}자가 그대로 있습니다",
                  f"{item.cover} · {_rect_text(item.rect)} · 렌더 std {item.std:.1f} · 샘플 '{item.sample}'",
                  "이 자리를 진짜로 지우려면 redact_plan → apply_redact")


@rule("hidden-annot-text", "주석이 덮은 글자가 남음", BLOCK, "노출",
      "검은 사각형·하이라이트 주석의 사각형 안에 있는 글자",
      "주석이 글자를 가리지 않고 옆에 붙어 있거나, 주석 자체가 메모라면 문제가 아니다.")
def hidden_annot(facts: DocFacts, options: Options) -> Iterable[Finding]:
    for item in _hidden(facts, "annot"):
        yield _at("hidden-annot-text", item.page,
                  f"{item.cover} 아래 글자 {item.chars}자가 남아 있습니다",
                  f"{_rect_text(item.rect)} · 렌더 std {item.std:.1f} · 샘플 '{item.sample}'",
                  "주석을 지워도 글자는 남습니다 — 글자를 지워야 합니다")


@rule("hidden-image-text", "이미지가 덮은 글자가 남음", WARN, "노출",
      "불투명 이미지 사각형 안에 들어 있는 글자 — 렌더에서 평평한 경우만",
      "이미지가 배경이고 글자를 위에 얹은 경우, 이미지에 투명도가 있는 경우.")
def hidden_image(facts: DocFacts, options: Options) -> Iterable[Finding]:
    for item in _hidden(facts, "image"):
        yield _at("hidden-image-text", item.page,
                  f"이미지 아래 글자 {item.chars}자가 남아 있습니다",
                  f"{_rect_text(item.rect)} · 렌더 std {item.std:.1f} · 샘플 '{item.sample}'",
                  "이미지로 덮는 대신 그 자리를 지우고 이미지를 다시 넣으세요")


@rule("white-text", "흰 글자가 배경에 묻힘", BLOCK, "노출",
      "흰색 글자 중 렌더한 자리가 평평한 것(화면에서 보이지 않는 것)",
      "어두운 배경 위의 흰 글자는 렌더에서 대비가 보이므로 문제가 아니다.")
def white_text(facts: DocFacts, options: Options) -> Iterable[Finding]:
    for item in _hidden(facts, "white"):
        yield _at("white-text", item.page,
                  f"보이지 않는 흰 글자 {item.chars}자",
                  f"{_rect_text(item.rect)} · 렌더 std {item.std:.1f} · 샘플 '{item.sample}'",
                  "숨긴 텍스트로 보입니다 — 지우거나 색을 바꾸세요")


@rule("tiny-text", "2pt 미만 글자", BLOCK, "노출",
      "글자 크기가 2pt 보다 작은 글자",
      "도장·바코드·워터마크처럼 일부러 아주 작게 찍는 요소. 다만 복사하면 읽힌다.")
def tiny_text(facts: DocFacts, options: Options) -> Iterable[Finding]:
    for page in facts.pages:
        tiny = [char for char in page.chars if char.ch.strip() and char.size < options.tiny_pt]
        if len(tiny) >= 3:
            sample = "".join(char.ch for char in tiny)[:24]
            yield _at("tiny-text", page.number, f"{len(tiny)}자가 {options.tiny_pt:g}pt 미만",
                      f"가장 작은 크기 {min(char.size for char in tiny):.2f}pt · 샘플 '{sample[:3]}…'",
                      "숨긴 텍스트인지 확인하고, 아니면 2pt 이상으로")


@rule("offscreen-text", "페이지 밖 글자", WARN, "노출",
      "쪽 사각형을 완전히 벗어난 글자(잘린 영역에 남은 내용)",
      "페이지에 일부러 넣는 인쇄 표시(재단선·바코드)가 쪽 밖에 있는 경우.")
def offscreen(facts: DocFacts, options: Options) -> Iterable[Finding]:
    for page in facts.pages:
        outside = [char for char in page.chars if char.ch.strip() and (
            char.bbox[2] <= 0 or char.bbox[3] <= 0
            or char.bbox[0] >= page.width or char.bbox[1] >= page.height)]
        if outside:
            yield _at("offscreen-text", page.number, f"쪽 밖에 글자 {len(outside)}자",
                      f"샘플 '{''.join(char.ch for char in outside)[:3]}…'",
                      "화면에는 안 보이지만 복사·검색에는 나옵니다")


@rule("metadata-author", "메타데이터에 작성자", WARN, "노출",
      "Info 사전의 Author·Creator 값",
      "공개 문서라 작성자를 밝히는 것이 의도된 경우.")
def metadata_author(facts: DocFacts, options: Options) -> Iterable[Finding]:
    author = facts.metadata.get("author", "").strip()
    creator = facts.metadata.get("creator", "").strip()
    if author:
        yield _at("metadata-author", 0, f"작성자 '{author}'", "Info/Author",
                  "메타데이터를 비우려면 apply_redact 의 strip_metadata")
    if creator and creator.lower() not in ("anonymous", "unspecified") and "@" in creator:
        yield _at("metadata-author", 0, f"만든 프로그램에 사용자 값 '{creator}'", "Info/Creator")


@rule("metadata-path", "메타데이터에 로컬 경로", WARN, "노출",
      "Info·XMP 값에 들어 있는 C:\\Users\\… · /Users/… · /home/… 같은 경로",
      "서버가 만든 문서라 경로가 의미 없는 경우도 있지만, 보통 사용자 이름이 함께 남는다.")
def metadata_path(facts: DocFacts, options: Options) -> Iterable[Finding]:
    pattern = re.compile(r"(?:[A-Za-z]:\\\\?|/Users/|/home/|\\\\Users\\)[^\"'<>]{2,80}")
    for key, value in facts.metadata.items():
        match = pattern.search(value or "")
        if match:
            yield _at("metadata-path", 0, f"{key} 에 경로", match.group(0)[:60], "메타데이터 비우기")
    match = pattern.search(facts.xmp or "")
    if match:
        yield _at("metadata-path", 0, "XMP 에 경로", match.group(0)[:60], "XMP 제거")


@rule("metadata-draft", "메타데이터에 초안 표시", INFO, "노출",
      "제목·주제에 초안·사본·draft·최종최종 같은 말",
      "일부러 버전을 제목에 남기는 작업 문서.")
def metadata_draft(facts: DocFacts, options: Options) -> Iterable[Finding]:
    pattern = re.compile(r"초안|사본|복사본|draft|최종\s*최종|final\s*final|검토용|v\d+", re.IGNORECASE)
    for key in ("title", "subject", "keywords"):
        value = facts.metadata.get(key, "")
        if value and pattern.search(value):
            yield _at("metadata-draft", 0, f"{key} '{value[:40]}'", "보내는 문서에 초안 표시가 남습니다")


@rule("xmp-history", "XMP 에 편집 이력", WARN, "노출",
      "XMP 에 xmpMM:History · DerivedFrom · originalDocumentID 가 있는지",
      "편집 이력을 남기는 것이 규정인 문서(계약·감사).")
def xmp_history(facts: DocFacts, options: Options) -> Iterable[Finding]:
    xmp = facts.xmp or ""
    for key, label in (("xmpMM:History", "편집 이력"), ("DerivedFrom", "원본 문서"),
                       ("originalDocumentID", "원본 ID")):
        if key in xmp:
            yield _at("xmp-history", 0, f"XMP 에 {label} ({key})", "이전 판·원본이 함께 남습니다")


@rule("attachment", "첨부파일", WARN, "노출",
      "PDF 안에 들어 있는 첨부파일 이름",
      "첨부가 의도된 배포물(견적서·세금계산서 묶음).")
def attachment(facts: DocFacts, options: Options) -> Iterable[Finding]:
    if facts.attachments:
        yield _at("attachment", 0, f"첨부 {len(facts.attachments)}개",
                  ", ".join(facts.attachments[:5]))


@rule("hidden-layer", "꺼 둔 레이어", WARN, "노출",
      "OCG(레이어) 중 화면에서 꺼져 있는 것",
      "레이어를 켜고 끄는 것이 이 문서의 기능인 경우(도면·지도).")
def hidden_layer(facts: DocFacts, options: Options) -> Iterable[Finding]:
    off = [layer for layer in facts.ocgs if not layer.get("on", True)]
    if off:
        names = ", ".join(str(layer.get("name", "?")) for layer in off[:5])
        yield _at("hidden-layer", 0, f"꺼진 레이어 {len(off)}개", names,
                  "화면에서 꺼도 파일에는 들어 있습니다")


@rule("secret-pattern", "지워야 할 번호가 남음", BLOCK, "노출",
      "주민등록번호·카드번호·여권번호 모양의 문자열",
      "가짜 예시 번호(000000-0000000)이거나, 원래 보여 주려고 넣은 번호.")
def secret_pattern(facts: DocFacts, options: Options) -> Iterable[Finding]:
    for hit in facts.secrets:
        if hit.kind in ("rrn", "card", "passport"):
            name = {"rrn": "주민등록번호", "card": "카드번호", "passport": "여권번호"}[hit.kind]
            yield _at("secret-pattern", hit.page, f"{name} 모양 {hit.count}건",
                      f"'{hit.sample}' — 값은 보고서에 옮기지 않습니다",
                      "apply_redact 로 그 자리를 지우세요")


@rule("contact-info", "연락처가 남음", WARN, "노출",
      "전화번호·이메일·계좌번호로 보이는 숫자",
      "연락처를 일부러 넣은 명함·안내문·청구서.")
def contact_info(facts: DocFacts, options: Options) -> Iterable[Finding]:
    for hit in facts.secrets:
        if hit.kind in ("phone", "email", "account"):
            name = {"phone": "전화번호", "email": "이메일", "account": "계좌번호"}[hit.kind]
            yield _at("contact-info", hit.page, f"{name} {hit.count}건", f"'{hit.sample}'",
                      "보낼 곳에 따라 지우세요")


@rule("form-values", "폼에 채워진 값", INFO, "노출",
      "채워진 입력 칸(위젯)의 수",
      "받는 사람이 채우라고 비워 둔 서식.")
def form_values(facts: DocFacts, options: Options) -> Iterable[Finding]:
    for page in facts.pages:
        if page.widgets:
            yield _at("form-values", page.number, f"채워진 칸 {page.widgets}개",
                      "값은 눈에 보이지만, 지우지 않으면 그대로 전달됩니다")


@rule("annotation-note", "메모·주석이 남음", INFO, "노출",
      "글자·메모 주석(Text·FreeText·Highlight)과 작성자 이름",
      "검토 표시를 일부러 남기는 교정본.")
def annotation_note(facts: DocFacts, options: Options) -> Iterable[Finding]:
    notes = []
    for page in facts.pages:
        for annot in page.annots:
            if annot.kind in ("Text", "FreeText", "Highlight", "StrikeOut", "Underline", "Ink") and annot.content:
                notes.append((page.number, annot))
    if notes:
        first = notes[0][1]
        yield _at("annotation-note", notes[0][0], f"메모 {len(notes)}개",
                  f"'{first.content[:30]}'" + (f" · 작성자 {first.title}" if first.title else ""))


# ---------------------------------------------------------------- 전달
@rule("no-text-layer", "스캔본 (글자 없음)", WARN, "전달",
      "문서 전체에 글자가 하나도 없고 이미지로만 되어 있는지",
      "그림만 있는 문서(포스터·사진)라 검색할 글자가 없는 것이 정상인 경우.")
def no_text_layer(facts: DocFacts, options: Options) -> Iterable[Finding]:
    if facts.pages and not facts.has_text:
        images = sum(len(page.images) for page in facts.pages)
        yield _at("no-text-layer", 0, f"글자 0자 · 이미지 {images}개",
                  "검색·복사·번역이 안 됩니다",
                  "원본이 있으면 텍스트 PDF 로 다시 내보내세요")


@rule("scan-page", "일부 쪽만 스캔", INFO, "전달",
      "글자는 없고 이미지만 있는 쪽이 섞여 있는지",
      "서명·도장 받은 쪽을 스캔해 넣는 것이 의도된 경우.")
def scan_page(facts: DocFacts, options: Options) -> Iterable[Finding]:
    scanned = [page for page in facts.pages if not page.text.strip() and page.images]
    total = len(facts.pages)
    if scanned and facts.has_text and len(scanned) < total:
        pages = ", ".join(str(page.number) for page in scanned[:6])
        yield _at("scan-page", scanned[0].number, f"{len(scanned)}/{total}쪽이 이미지뿐",
                  f"{pages}" + (" …" if len(scanned) > 6 else ""), "그 쪽만 OCR 을 걸면 검색됩니다")


@rule("mixed-page-size", "쪽 크기가 섞임", WARN, "전달",
      "쪽마다 (가로, 세로)를 mm 로 반올림해 비교",
      "일부러 다른 크기를 넣는 부록·도면.")
def mixed_size(facts: DocFacts, options: Options) -> Iterable[Finding]:
    sizes: dict[tuple[int, int], list[int]] = {}
    for page in facts.pages:
        key = (round(page.width_mm), round(page.height_mm))
        sizes.setdefault(key, []).append(page.number)
    if len(sizes) > 1:
        shown = " · ".join(f"{w}×{h}mm {len(pages)}쪽" for (w, h), pages in sorted(sizes.items()))
        yield _at("mixed-page-size", 0, f"쪽 크기 {len(sizes)}종", shown,
                  "인쇄·편집에서 잘리거나 여백이 어긋납니다")


@rule("not-a4", "A4 가 아닌 쪽", INFO, "전달",
      "A4(210×297mm)와 3pt 이상 차이 나는지",
      "Letter·법정 서식·도면처럼 다른 규격이 정해진 문서.")
def not_a4(facts: DocFacts, options: Options) -> Iterable[Finding]:
    if not facts.pages:
        return
    a4 = (595.28, 841.89)
    off = [page for page in facts.pages
           if abs(page.width - a4[0]) > 3 and abs(page.width - a4[1]) > 3]
    if off:
        first = off[0]
        yield _at("not-a4", first.number, f"{first.width_mm:.0f}×{first.height_mm:.0f}mm",
                  f"{len(off)}/{len(facts.pages)}쪽", "A4 로 맞추려면 인쇄 설정을 확인하세요")


@rule("mixed-orientation", "가로·세로가 섞임", INFO, "전달",
      "쪽 회전과 가로/세로 방향이 섞여 있는지",
      "가로 표·도면을 일부러 넣는 보고서.")
def mixed_orientation(facts: DocFacts, options: Options) -> Iterable[Finding]:
    kinds = {"세로": 0, "가로": 0}
    for page in facts.pages:
        kinds["가로" if page.width > page.height else "세로"] += 1
    if kinds["가로"] and kinds["세로"]:
        yield _at("mixed-orientation", 0, f"세로 {kinds['세로']}쪽 · 가로 {kinds['가로']}쪽")


@rule("font-not-embedded", "글꼴이 파일에 없음", WARN, "전달",
      "기본 14종이 아닌 글꼴이 포함되지 않았는지",
      "Helvetica·Times·Courier 처럼 어디에나 있는 기본 글꼴만 쓴 경우.")
def font_not_embedded(facts: DocFacts, options: Options) -> Iterable[Finding]:
    missing: dict[str, list[int]] = {}
    for page in facts.pages:
        for font in page.fonts:
            name = (font.basefont or "").split("+")[-1].replace("-", "").lower()
            if font.embedded or name.startswith(BASE14) or "helvetica" in name:
                continue
            if any(token in name for token in ("arial", "times", "courier", "calibri", "malgun")):
                continue
            missing.setdefault(font.basefont, []).append(page.number)
    if missing:
        names = ", ".join(list(missing)[:4])
        yield _at("font-not-embedded", missing[list(missing)[0]][0],
                  f"포함되지 않은 글꼴 {len(missing)}종", names,
                  "다른 PC 에서 글자가 바뀌거나 네모로 보입니다")


@rule("file-too-large", "메일에 못 붙이는 크기", WARN, "전달",
      f"파일 크기와 한도(기본 20MB)",
      "링크로 보내는 것이 정해진 큰 문서.")
def file_too_large(facts: DocFacts, options: Options) -> Iterable[Finding]:
    size_mb = facts.size_bytes / (1024 * 1024)
    if size_mb > options.max_file_mb:
        yield _at("file-too-large", 0, f"{size_mb:.1f}MB",
                  f"한도 {options.max_file_mb:g}MB 를 {size_mb - options.max_file_mb:.1f}MB 넘음",
                  "이미지를 줄이거나 redact 로 다시 저장하면 대개 작아집니다")


@rule("file-near-limit", "한도에 가까운 크기", INFO, "전달",
      f"파일 크기가 {10}MB 를 넘는지",
      "한도가 더 큰 곳으로 보내는 경우.")
def file_near_limit(facts: DocFacts, options: Options) -> Iterable[Finding]:
    size_mb = facts.size_bytes / (1024 * 1024)
    if options.near_file_mb <= size_mb <= options.max_file_mb:
        yield _at("file-near-limit", 0, f"{size_mb:.1f}MB",
                  f"경고선 {options.near_file_mb:g}MB · 한도 {options.max_file_mb:g}MB")


@rule("too-many-pages", "쪽 수가 많음", INFO, "전달",
      f"쪽 수가 {100}쪽을 넘는지",
      "원래 긴 문서(논문·매뉴얼).")
def too_many_pages(facts: DocFacts, options: Options) -> Iterable[Finding]:
    if facts.page_count > options.max_pages:
        yield _at("too-many-pages", 0, f"{facts.page_count}쪽", f"기준 {options.max_pages}쪽")


@rule("encrypted", "암호가 걸려 있음", WARN, "전달",
      "PDF 암호화 여부와 권한",
      "암호를 함께 알려 주기로 한 경우.")
def encrypted(facts: DocFacts, options: Options) -> Iterable[Finding]:
    if facts.encrypted:
        yield _at("encrypted", 0, "암호화된 PDF", "수신자가 비밀번호 없이 열지 못할 수 있습니다")


@rule("permissions-restricted", "복사·인쇄 제한", INFO, "전달",
      "권한 비트에서 복사·인쇄가 막혀 있는지",
      "제한을 일부러 건 배포본.")
def permissions_restricted(facts: DocFacts, options: Options) -> Iterable[Finding]:
    if facts.permissions in (-1, 0xFFFFFFFF):
        return
    blocked = []
    if not facts.permissions & 16:
        blocked.append("복사")
    if not facts.permissions & 4:
        blocked.append("인쇄")
    if blocked:
        yield _at("permissions-restricted", 0, " · ".join(blocked) + " 금지",
                  f"권한 비트 {facts.permissions}")


@rule("blank-page", "빈 쪽", INFO, "전달",
      "글자·이미지·도형이 모두 없는 쪽",
      "일부러 넣는 간지(빈 페이지).")
def blank_page(facts: DocFacts, options: Options) -> Iterable[Finding]:
    blanks = [page.number for page in facts.pages
              if not page.text.strip() and not page.images and not page.shapes]
    if blanks:
        yield _at("blank-page", blanks[0], f"빈 쪽 {len(blanks)}개",
                  ", ".join(str(number) for number in blanks[:8]),
                  "쪽 번호를 맞추려고 넣은 것이 아니라면 지우세요")


@rule("low-dpi-image", "이미지 해상도가 낮음", WARN, "전달",
      "쪽 면적의 25% 이상을 차지하는 이미지의 실효 DPI",
      "원래 저해상도가 의도된 스타일(픽셀 아트·흐림 효과).")
def low_dpi(facts: DocFacts, options: Options) -> Iterable[Finding]:
    for page in facts.pages:
        for image in page.images:
            share = 1.0 if not page.area else (
                max(0.0, image.bbox[2] - image.bbox[0]) * max(0.0, image.bbox[3] - image.bbox[1]) / page.area)
            if share >= 0.25 and 0 < image.dpi < options.min_dpi:
                yield _at("low-dpi-image", page.number, f"실효 {image.dpi:.0f}DPI",
                          f"픽셀 {image.px_width}×{image.px_height} · 쪽의 {share:.0%}",
                          "인쇄하면 흐릿합니다 — 150DPI 이상으로 다시 넣으세요")


# ---------------------------------------------------------------- 읽기
@rule("font-too-small", "본문 글자가 작음", WARN, "읽기",
      f"{6}pt 미만 글자의 수(2pt 미만은 tiny-text 로 따로)",
      "각주·캡션·법정 고지문처럼 작게 찍는 것이 정해진 글자.")
def font_small(facts: DocFacts, options: Options) -> Iterable[Finding]:
    for page in facts.pages:
        small = [char for char in page.chars
                 if char.ch.strip() and options.tiny_pt <= char.size < options.body_pt]
        if len(small) >= 20:
            yield _at("font-too-small", page.number, f"{len(small)}자가 {options.body_pt:g}pt 미만",
                      f"가장 작은 크기 {min(char.size for char in small):.1f}pt",
                      "인쇄하면 읽기 어렵습니다")


@rule("text-clipped", "쪽 경계에서 잘린 글자", WARN, "읽기",
      "쪽 사각형을 1pt 넘게 벗어난 글자(일부만 남은 경우)",
      "재단 여백을 일부러 넘기는 디자인.")
def text_clipped(facts: DocFacts, options: Options) -> Iterable[Finding]:
    for page in facts.pages:
        clipped = []
        for char in page.chars:
            if not char.ch.strip():
                continue
            out_x = char.bbox[0] < -1 or char.bbox[2] > page.width + 1
            out_y = char.bbox[1] < -1 or char.bbox[3] > page.height + 1
            fully_out = (char.bbox[2] <= 0 or char.bbox[0] >= page.width
                         or char.bbox[3] <= 0 or char.bbox[1] >= page.height)
            if (out_x or out_y) and not fully_out:
                clipped.append(char)
        if clipped:
            yield _at("text-clipped", page.number, f"잘린 글자 {len(clipped)}자",
                      f"샘플 '{''.join(char.ch for char in clipped)[:3]}…'",
                      "인쇄하면 글자가 반쯤 사라집니다")


@rule("text-overlap", "글자끼리 겹침", INFO, "읽기",
      "같은 쪽 글자 상자끼리 겹치는 비율(세로 30% 이상, 가로 60% 이상, 다른 글자)",
      "취소선·도장·강조처럼 일부러 겹쳐 찍는 요소.")
def text_overlap(facts: DocFacts, options: Options) -> Iterable[Finding]:
    for page in facts.pages:
        spans = [span for span in page.spans if span.text.strip()][:300]
        hits = 0
        for index, first in enumerate(spans):
            for second in spans[index + 1:]:
                if first.text == second.text:
                    continue
                ax0, ay0, ax1, ay1 = first.bbox
                bx0, by0, bx1, by1 = second.bbox
                x = max(0.0, min(ax1, bx1) - max(ax0, bx0))
                y = max(0.0, min(ay1, by1) - max(ay0, by0))
                if not x or not y:
                    continue
                area = max(1e-6, (ax1 - ax0) * (ay1 - ay0))
                if x / max(1e-6, ax1 - ax0) > 0.6 and y * x / area > options.overlap_ratio:
                    hits += 1
                    if hits >= 1:
                        yield _at("text-overlap", page.number, f"겹친 글자 상자 {hits}곳",
                                  f"'{first.text[:16]}' ↔ '{second.text[:16]}'")
                        break
            if hits:
                break


@rule("low-contrast", "연한 글자", INFO, "읽기",
      "글자색 밝기가 0.80 보다 밝은 경우(흰 배경 기준 대비 3:1 미만)",
      "어두운 배경 위의 밝은 글자, 일부러 흐리게 만든 배경 글자.")
def low_contrast(facts: DocFacts, options: Options) -> Iterable[Finding]:
    for page in facts.pages:
        light = 0
        sample = ""
        for char in page.chars:
            if not char.ch.strip() or char.size < options.body_pt:
                continue
            r, g, b = (char.color >> 16) & 0xFF, (char.color >> 8) & 0xFF, char.color & 0xFF
            luma = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0
            if luma > options.light_luma:
                light += 1
                sample = sample or char.ch
        if light >= 20:
            yield _at("low-contrast", page.number, f"연한 글자 {light}자",
                      "인쇄하면 거의 안 보입니다")


@rule("no-margin", "여백이 5mm 미만", INFO, "읽기",
      "쪽 가장자리에서 5mm 안쪽까지 닿는 글자",
      "꽉 찬 디자인·라벨처럼 여백이 없는 것이 의도된 경우.")
def no_margin(facts: DocFacts, options: Options) -> Iterable[Finding]:
    margin = options.margin_mm * 72 / 25.4
    for page in facts.pages:
        tight = [char for char in page.chars if char.ch.strip() and (
            char.bbox[0] < margin or char.bbox[1] < margin
            or char.bbox[2] > page.width - margin or char.bbox[3] > page.height - margin)]
        if len(tight) >= 10:
            yield _at("no-margin", page.number, f"가장자리 글자 {len(tight)}자",
                      f"기준 {options.margin_mm:g}mm", "인쇄기에서 잘릴 수 있습니다")


@rule("rotated-page", "돌아간 쪽", INFO, "읽기",
      "쪽 회전 값이 0 이 아닌 쪽",
      "가로 표를 세로 문서에 넣으려고 돌린 경우.")
def rotated(facts: DocFacts, options: Options) -> Iterable[Finding]:
    turned = [page.number for page in facts.pages if page.rotation % 360]
    if turned:
        yield _at("rotated-page", turned[0], f"회전된 쪽 {len(turned)}개",
                  ", ".join(str(number) for number in turned[:6]))


@rule("dense-text", "한 쪽에 글자가 너무 많음", INFO, "읽기",
      f"한 쪽 글자 수가 {3000}자를 넘는지",
      "사전·부록·코드 목록처럼 빽빽한 것이 정상인 문서.")
def dense_text(facts: DocFacts, options: Options) -> Iterable[Finding]:
    for page in facts.pages:
        count = sum(1 for char in page.chars if char.ch.strip())
        if count > options.dense_chars:
            yield _at("dense-text", page.number, f"{count}자",
                      f"기준 {options.dense_chars}자", "줄 간격·글자 크기를 확인하세요")


# ---------------------------------------------------------------- 확인 (지운 뒤)
@rule("secret-after-redact", "지운 뒤에도 번호가 남음", BLOCK, "확인",
      "redact 뒤 같은 자리에서 다시 찾은 주민번호·카드·여권 모양",
      "지우기 전부터 없던 경우(확인 단계에서 걸릴 일 없음).")
def secret_after(facts: DocFacts, options: Options) -> Iterable[Finding]:
    for hit in facts.secrets:
        if hit.kind in ("rrn", "card", "passport"):
            yield _at("secret-after-redact", hit.page, f"남은 {hit.kind} {hit.count}건",
                      f"'{hit.sample}'", "다른 쪽·주석·메타데이터에 남았는지 확인하세요")


@rule("text-lost", "지우면서 다른 글자가 사라짐", WARN, "확인",
      "지운 사각형 밖에서 사라진 글자 수(전/후 비교)",
      "지운 자리와 겹쳐 함께 사라진 것이 의도된 경우.")
def text_lost(facts: DocFacts, options: Options) -> Iterable[Finding]:
    lost = facts.stats.get("lost_chars") if hasattr(facts, "stats") else None
    if lost:
        yield _at("text-lost", 0, f"지운 자리 밖에서 {lost}자 사라짐",
                  "원본과 대조해 확인하세요")


@rule("metadata-after-redact", "지운 뒤에도 메타데이터에 이름", WARN, "확인",
      "redact 뒤 Author·Creator·XMP 가 남았는지",
      "메타데이터를 남기기로 한 경우.")
def metadata_after(facts: DocFacts, options: Options) -> Iterable[Finding]:
    author = facts.metadata.get("author", "").strip()
    if author:
        yield _at("metadata-after-redact", 0, f"작성자 '{author}' 가 남음", "strip_metadata 를 켜세요")


@rule("page-count-changed", "쪽 수가 바뀜", WARN, "확인",
      "지우기 전/후 쪽 수",
      "원본에 빈 쪽이 있어 일부러 지운 경우.")
def page_count_changed(facts: DocFacts, options: Options) -> Iterable[Finding]:
    before = facts.stats.get("pages_before") if hasattr(facts, "stats") else None
    after = facts.page_count
    if before and before != after:
        yield _at("page-count-changed", 0, f"{before}쪽 → {after}쪽")


@rule("size-changed", "크기가 오히려 커짐", INFO, "확인",
      "지우기 전/후 파일 크기",
      "원본이 이미 압축이 잘 된 경우.")
def size_changed(facts: DocFacts, options: Options) -> Iterable[Finding]:
    before = facts.stats.get("size_before") if hasattr(facts, "stats") else None
    after = facts.size_bytes
    if before and after > before * 1.02:
        yield _at("size-changed", 0, f"{before / 1048576:.1f}MB → {after / 1048576:.1f}MB")


# ---------------------------------------------------------------- 채점
VERIFY_RULES = ("secret-after-redact", "text-lost", "metadata-after-redact",
                "page-count-changed", "size-changed")


def evaluate(facts: DocFacts, options: Options | None = None, *, include_verify: bool = False) -> Report:
    options = options or Options()
    findings: list[Finding] = []
    checked = 0
    for rule_id, info in RULES.items():
        if (info.group == "확인") != include_verify:
            continue
        if info.group == "확인" and rule_id not in VERIFY_RULES:
            continue
        checked += 1
        for finding in _CHECKS[rule_id](facts, options) or []:
            findings.append(finding)
    findings.sort(key=lambda finding: (SEVERITY_ORDER[finding.severity], finding.page, finding.rule_id))
    penalty = 0
    for rule_id in {finding.rule_id for finding in findings}:
        penalty += PENALTY[RULES[rule_id].severity]
    score = max(0, 100 - penalty)
    blocked = any(finding.severity == BLOCK for finding in findings)
    if blocked or score < 70:
        verdict = "보류"
    elif score < 90:
        verdict = "주의"
    else:
        verdict = "통과"
    stats = {
        "pages": facts.page_count,
        "pages_inspected": facts.pages_inspected,
        "chars": sum(1 for char in facts.text if char.strip()),
        "size_mb": round(facts.size_bytes / (1024 * 1024), 2),
        "hidden": sum(1 for item in facts.hidden if item.flat),
        "hidden_candidates": len(facts.hidden),
        "secrets": sum(hit.count for hit in facts.secrets),
    }
    return Report(score, verdict, findings, checked, stats)


def catalog() -> list[RuleInfo]:
    order = {group: index for index, group in enumerate(GROUPS)}
    return sorted(RULES.values(), key=lambda info: (order.get(info.group, 99),
                                                    SEVERITY_ORDER[info.severity], info.id))


def explain(rule_id: str) -> str:
    info = RULES[rule_id]
    return (f"[{SEVERITY_LABEL[info.severity]}] {info.id} — {info.title}\n"
            f"  재는 것: {info.checks}\n  문제 아닌 때: {info.fine_when}")
