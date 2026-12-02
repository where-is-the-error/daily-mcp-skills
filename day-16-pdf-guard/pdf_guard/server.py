"""MCP 배선 — 열두 툴. 읽기는 파일에서, 지우기는 새 파일에만.

    python -m pdf_guard.server

    {"mcpServers": {"pdf-guard": {
      "command": "python", "args": ["-m", "pdf_guard.server"],
      "env": {"PDF_GUARD_DIR": "/path/to/pdfs"}}}}

`PDF_GUARD_DIR` 를 주면 상대 경로가 그 폴더 안으로 제한된다.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import report as reportmod
from . import rules
from .inspect import inspect, render_page as render_page_file
from .redact import apply_plan, plan, plan_text
from .report import LIMITS
from .store import Store

OVERVIEW_TEXT = """pdf-guard — 보내기 전에 이 PDF 가 '무엇을 같이 보내는지' 잰다.

1. open_pdf 로 한 파일을 읽습니다 → ref.
2. check_pdf 는 규칙 36종을 돌려 점수·판정(통과/주의/보류)을 냅니다.
   find_problems 는 걸린 것만, hidden_regions 는 덮여서 안 보이는데 파일에 남은 글자를,
   secret_hits 는 주민번호·카드·전화·이메일 모양을 보여 줍니다.
3. redact_plan 은 무엇을 지울지 미리 보여 주고(dry run), apply_redact 는 새 파일에 진짜로 지웁니다.
4. compare_pdfs 로 지우기 전/후를 같은 규칙으로 다시 재서 남은 것이 0인지 확인합니다.

이 도구가 서는 자리
· '검은 칸으로 가렸다'와 '파일에서 지웠다'는 다릅니다. 가린 글자는 복사·검색·AI 요약에 그대로 나옵니다.
· 그래서 세는 것: 어두운 도형·주석·이미지 아래 글자, 흰 글자, 2pt 미만 글자, 쪽 밖 글자,
  메타데이터·XMP·첨부·꺼 둔 레이어·폼 값, 번호 모양, 글꼴 포함, 쪽 크기·방향·여백·해상도.
· 지우는 것은 글자와 그 자리뿐입니다. 무엇을 대신 넣을지는 정하지 않습니다.

""" + LIMITS

mcp = MCPServer(
    name="pdf-guard",
    title="pdf-guard",
    version="0.1.0",
    instructions=(
        "PDF 를 보내기 전에 파일에 남은 것을 잽니다. open_pdf 로 읽고 check_pdf 로 규칙 36종을 돌린 뒤, "
        "hidden_regions·secret_hits 로 무엇이 남았는지 확인하고, redact_plan 으로 지울 자리를 확인한 다음 "
        "apply_redact 로 새 파일에 지웁니다. 스캔 이미지 안의 글자(OCR)와 번호의 진위는 판정하지 않습니다."
    ),
)

STORE = Store()


def _root() -> Path | None:
    root = os.environ.get("PDF_GUARD_DIR")
    return Path(root) if root else None


def _path(value: str) -> str:
    path = Path(value).expanduser()
    if path.is_absolute():
        return str(path)
    root = _root()
    return str(root / path) if root else str(path)


def _fail(exc: Exception) -> str:
    return f"⚠️ {exc}"


def _open(ref: str):
    return STORE.get(ref)


@mcp.tool()
def open_pdf(path: str, dpi: int = 150, max_pages: int = 200, deep: bool = True) -> str:
    """PDF 한 개를 읽어 ref 를 준다 (판정 없음).

    deep=False 면 화면 렌더 없이 파일 안만 본다 — 빠르지만 '안 보이는 글자'는 못 잡는다.
    """
    try:
        facts = inspect(_path(path), dpi=dpi, max_pages=max_pages, deep=deep)
        ref = STORE.put(facts, origin=path)
        lines = [reportmod.summary_text(facts), ""]
        if not deep:
            lines.append("deep=False — 화면 렌더를 하지 않아 덮인 글자 판정은 비어 있습니다.")
        lines.append(f"ref: {ref} — 이 ref 로 check_pdf · hidden_regions · redact_plan 을 부르세요")
        return "\n".join(lines)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def check_pdf(ref: str, severity: str = "info") -> str:
    """규칙 36종으로 재고 점수·판정을 낸다. severity: block · warn · info."""
    try:
        entry = _open(ref)
        result = rules.evaluate(entry.facts, entry.options)
        return (reportmod.summary_text(entry.facts) + "\n\n"
                + reportmod.report_text(result, entry.facts, severity=severity))
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def find_problems(ref: str, severity: str = "block") -> str:
    """걸린 규칙만, 규칙별로 묶어서 — 몇 쪽에서 몇 번 걸렸는지."""
    try:
        entry = _open(ref)
        result = rules.evaluate(entry.facts, entry.options)
        wanted = {"block": {"block"}, "warn": {"block", "warn"},
                  "info": {"block", "warn", "info"}}.get(severity.lower(), {"block", "warn", "info"})
        shown = [finding for finding in result.findings if finding.severity in wanted]
        lines = [
            f"{ref} · {reportmod.name_of(entry.facts)} · 점수 {result.score}/100 · 판정 {result.verdict}",
            f"막음 {len(result.by_severity(rules.BLOCK))} · 주의 {len(result.by_severity(rules.WARN))}"
            f" · 참고 {len(result.by_severity(rules.INFO))}",
        ]
        if not shown:
            lines.append("걸린 항목이 없습니다.")
            return "\n".join(lines)
        lines.append("")
        per_rule: dict[str, list[int]] = {}
        for finding in shown:
            per_rule.setdefault(finding.rule_id, []).append(finding.page)
        for rule_id, pages in sorted(per_rule.items(),
                                     key=lambda item: rules.SEVERITY_ORDER[rules.RULES[item[0]].severity]):
            info = rules.RULES[rule_id]
            where = ", ".join(f"{page}쪽" for page in pages[:6] if page) or "파일"
            lines.append(f"  [{rules.SEVERITY_LABEL[info.severity]}] {rule_id} × {len(pages)} — {info.title}")
            lines.append(f"        {where}" + (" …" if len(pages) > 6 else ""))
            lines.append(f"        문제 아닌 때: {info.fine_when}")
        lines.append("")
        lines.append(LIMITS)
        return "\n".join(lines)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def hidden_regions(ref: str) -> str:
    """덮여서 화면에는 안 보이는데 파일에는 남아 있는 글자 — 자리와 샘플."""
    try:
        entry = _open(ref)
        return reportmod.hidden_text(entry.facts)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def secret_hits(ref: str) -> str:
    """주민등록번호·카드·여권·전화·이메일·계좌번호 모양 — 값은 가려서."""
    try:
        entry = _open(ref)
        return reportmod.secrets_text(entry.facts)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def page_text(ref: str, page: int = 1, limit: int = 40) -> str:
    """한 쪽의 글자를 줄 단위로, 위치·크기와 함께 — 지울 자리를 눈으로 잡을 때."""
    try:
        entry = _open(ref)
        target = entry.facts.page(page)
        if target is None:
            raise IndexError(f"{page}쪽이 없습니다 (1~{entry.facts.page_count})")
        lines = [f"{ref} · {page}쪽 · {target.width_mm:.0f}×{target.height_mm:.0f}mm"
                 f" · 글자 {len(target.chars)}자"]
        rows = target.lines[:max(1, min(200, limit))]
        for index, line in enumerate(rows, start=1):
            text = "".join(char.ch for char in line).strip()
            if not text:
                continue
            left = min(char.bbox[0] for char in line)
            top = min(char.bbox[1] for char in line)
            size = max(char.size for char in line)
            lines.append(f"  {index:>3} ({left:>5.0f},{top:>5.0f})pt {size:>4.1f}pt  {text[:60]}")
        if len(target.lines) > len(rows):
            lines.append(f"  … 남은 줄 {len(target.lines) - len(rows)}개")
        if not target.chars:
            lines.append("  (글자 없음 — 이미지로만 된 쪽일 수 있습니다)")
        return "\n".join(lines)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def render_page(path: str, page: int = 1, dpi: int = 150, out_dir: str = "") -> str:
    """한 쪽을 PNG 로 그려 경로를 준다 — 원본은 건드리지 않는다."""
    try:
        target, width, height = render_page_file(_path(path), page, dpi=dpi,
                                                 out_dir=_path(out_dir) if out_dir.strip() else None)
        return f"저장: {target}\n{width}×{height}px · {dpi}DPI"
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def redact_plan(ref: str, include_contact: bool = False, strip_metadata: bool = True,
                drop_attachments: bool = True) -> str:
    """무엇을 지울지 미리 보여 준다 (dry run — 아무것도 쓰지 않는다)."""
    try:
        entry = _open(ref)
        built = plan(entry.facts, include_contact=include_contact, strip_metadata=strip_metadata,
                     drop_attachments=drop_attachments)
        result = rules.evaluate(entry.facts, entry.options)
        return ("dry run — 아직 아무것도 쓰지 않았습니다.\n" + plan_text(built, entry.facts) + "\n\n"
                f"지금 점수 {result.score}/100 · 판정 {result.verdict}\n"
                "적용하려면 apply_redact(ref, out_path) — 그 전에는 파일이 바뀌지 않습니다.")
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def apply_redact(ref: str, out_path: str = "", include_contact: bool = False,
                 strip_metadata: bool = True, drop_attachments: bool = True) -> str:
    """새 파일에 진짜로 지우고, 다시 열어 남은 것이 있는지 확인한다. 원본은 건드리지 않는다."""
    try:
        entry = _open(ref)
        built = plan(entry.facts, include_contact=include_contact, strip_metadata=strip_metadata,
                     drop_attachments=drop_attachments)
        if not built.items:
            return "지울 자리가 없습니다 — 파일을 쓰지 않았습니다."
        if out_path.strip():
            target = Path(_path(out_path))
        else:
            source = Path(entry.origin)
            target = source.with_name(source.stem + ".redacted.pdf")
        result = apply_plan(entry.origin, built, target)
        new_facts = result.after
        new_ref = STORE.put(new_facts, origin=str(target))
        before_report = rules.evaluate(entry.facts, entry.options)
        after_report = rules.evaluate(new_facts, entry.options)
        lines = [
            f"저장: {target}",
            f"지운 자리 {result.items}곳 · {result.pages}쪽 · 사라진 글자 {result.removed_chars}자"
            f" · 지운 자리 밖에서 잃은 글자 {result.lost_chars}자",
            f"메타데이터 {'비움' if result.strip_metadata else '그대로'}"
            f" · 첨부 {result.attachments_removed}개 버림"
            f" · 크기 {result.size_before / 1024:.1f}KB → {result.size_after / 1024:.1f}KB",
        ]
        if result.findings:
            lines.append("")
            lines.extend(f"  [{finding.label}] {finding.rule_id} — {finding.message}"
                         for finding in result.findings)
        else:
            lines.append("지운 뒤 확인: 지운 자리에 남은 글자 0 · 남은 번호 모양 0")
        lines.append("")
        lines.append(reportmod.compare_text(entry.facts, before_report, new_facts, after_report,
                                            lost_chars=result.lost_chars))
        lines.append("")
        lines.append(f"지운 파일 ref: {new_ref} (compare_pdfs 로 원본과 비교할 수 있습니다)")
        return "\n".join(lines)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def compare_pdfs(before_ref: str, after_ref: str) -> str:
    """두 PDF(지우기 전/후)를 같은 규칙으로 다시 재서 비교한다."""
    try:
        before = _open(before_ref)
        after = _open(after_ref)
        before_report = rules.evaluate(before.facts, before.options)
        after_report = rules.evaluate(after.facts, after.options)
        return reportmod.compare_text(before.facts, before_report, after.facts, after_report)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def rule_catalog() -> str:
    """규칙 41종 — 무엇을 재고, 언제 문제가 아닌지."""
    lines = []
    current = None
    for info in rules.catalog():
        if info.group != current:
            current = info.group
            lines.append(f"[{current}]")
        lines.append(f"  {rules.SEVERITY_LABEL[info.severity]:<3} {info.id:<22} {info.title}")
        lines.append(f"      재는 것: {info.checks}")
        lines.append(f"      문제 아닌 때: {info.fine_when}")
    lines.append("")
    lines.append(f"규칙 {len(rules.RULES)}종 — 그중 확인(지운 뒤) 규칙 {len(rules.VERIFY_RULES)}종은 "
                 f"apply_redact 뒤에만 돕니다.")
    return "\n".join(lines)


@mcp.tool()
def overview() -> str:
    """이 서버가 하는 일·하지 않는 일, 판정 기준."""
    return (OVERVIEW_TEXT + "\n"
            "점수: 막음 25 · 주의 8 · 참고 2 점씩, 규칙 하나는 한 번만 깎습니다. "
            "막음이 하나라도 있거나 70점 미만이면 '보류', 90점 미만이면 '주의', 그 위는 '통과'.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="pdf-guard MCP 서버 (stdio)")
    parser.add_argument("--dir", default=None, help="PDF 폴더 (PDF_GUARD_DIR)")
    args = parser.parse_args(argv)
    if args.dir:
        os.environ["PDF_GUARD_DIR"] = args.dir
    mcp.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
