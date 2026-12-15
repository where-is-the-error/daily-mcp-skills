"""MCP 배선 — 열여덟 툴. 읽기 전용: 원본을 고치지 않고, 매크로를 실행하지 않는다.

    python -m docx_guard.server

    {"mcpServers": {"docx-guard": {
      "command": "python", "args": ["-m", "docx_guard.server"],
      "env": {"DOCX_GUARD_DIR": "/path/to/workspace"}}}}

`DOCX_GUARD_DIR` 를 주면 경로가 그 폴더 밖으로 나가지 않는다. `clean_document` 만
새 파일을 쓰고, 그때도 **원본이 아닌 다른 경로**여야 한다.
"""

from __future__ import annotations

import functools
import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import access as AC, bundle as B, clean as CL, comments as CM
from . import hidden as H, links as L, media as MD, metadata as MT, ooxml
from . import pii as P, report, revisions as RV, rules, structure as ST
from .package import PackageError

mcp = MCPServer(
    name="docx-guard",
    title="docx-guard",
    version="0.1.0",
    instructions=(
        "제출 전에 DOCX 안을 읽습니다. open_document 로 파일을 열고 document_report 로 "
        "점수·판정(통과/주의/보류)을 봅니다. revision_report·comment_report·hidden_report 는 "
        "화면에 보이지 않는 것(변경 기록·메모·숨은 글자)을, metadata_report·external_report 는 "
        "문서 속성과 바깥 참조를, media_report·pii_report·access_report 는 사진·개인정보·접근성을 "
        "봅니다. clean_document 는 기록과 속성을 지운 사본을 새 파일로 쓰고 스스로 다시 잽니다. "
        "원본은 고치지 않고, 매크로·OLE 안쪽은 열지 않으며, 읽지 못한 것은 통과로 바꾸지 않습니다."
    ),
)

_STATE: dict[str, object] = {}


def safe(fn):
    @functools.wraps(fn)
    def inner(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ValueError, FileNotFoundError, KeyError, OSError, PackageError) as exc:
            return f"오류: {exc}"
    return inner


def _root() -> Path | None:
    root = os.environ.get("DOCX_GUARD_DIR")
    return Path(root).expanduser().resolve() if root else None


def _resolve(path: str) -> Path:
    root = _root()
    candidate = Path(path).expanduser()
    if root and not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    if root:
        try:
            resolved.relative_to(root)
        except ValueError:
            raise ValueError(f"{path} 는 DOCX_GUARD_DIR 밖입니다")
    if not resolved.exists():
        raise FileNotFoundError(str(resolved))
    return resolved


def _audit() -> B.Audit:
    audit = _STATE.get("audit")
    if audit is None:
        raise ValueError("먼저 open_document 로 문서를 여세요")
    return audit  # type: ignore[return-value]


def _package():
    audit = _audit()
    if audit.package is None:
        raise ValueError(f"이 문서를 읽지 못했습니다: {audit.open_error}")
    return audit.package


@mcp.tool()
@safe
def open_document(path: str) -> str:
    """DOCX 를 열고 요약한다 — 파트 수·크기·제목·작성자·판정."""
    target = _resolve(path)
    audit = B.audit_file(target)
    _STATE["audit"] = audit
    lines = [f"열었습니다: {audit.path.name}"]
    if audit.open_error:
        lines.append(f"읽지 못했습니다 — {audit.open_error}")
        return "\n".join(lines)
    lines.append(report.render_brief(audit))
    stats = audit.stats
    lines.append(f"문단 {stats['text']['paragraphs']} · 글자 {stats['text']['characters']} · "
                 f"변경 기록 {stats['revisions']['total']} · 메모 {stats['comments']['count']} · "
                 f"사진 {stats['media']['files']} · 바깥 관계 {stats['external']['external']}")
    return "\n".join(lines)


@mcp.tool()
@safe
def document_report() -> str:
    """열 문서의 전체 보고 — 점수·판정과 영역별 걸린 것, 한계."""
    return report.render_summary(_audit())


@mcp.tool()
@safe
def check_file(path: str) -> str:
    """열지 않고 한 번에 잰다 — 점수·판정만."""
    audit = B.audit_file(_resolve(path))
    _STATE["audit"] = audit
    return report.render_summary(audit, limit=6)


@mcp.tool()
@safe
def revision_report() -> str:
    """변경 내용 추적 — 지운 글자·넣은 글자·작성자·시각."""
    audit = _audit()
    package = _package()
    data = audit.stats["revisions"]
    lines = [f"변경 기록 {data['total']}건 (추가 {data['inserted']} · 삭제 {data['deleted']} · "
             f"서식 {data['format_changes']} · 이동 {data['moves']})",
             f"변경자 {', '.join(data['authors']) or '없음'} · "
             f"시각 {data['first'] or '-'} ~ {data['last'] or '-'}",
             f"표 안 기록 {data['in_table']}건"]
    if data["deleted_text"]:
        lines.append("지운 글자 — " + " / ".join(text[:60] for text in data["deleted_text"][:5]))
    if data["inserted_text"]:
        lines.append("넣은 글자 — " + " / ".join(text[:60] for text in data["inserted_text"][:5]))
    settings = RV.settings_state(package)
    lines.append(f"trackChanges {settings['track_changes']} · "
                 f"표시만 끔 {settings['markup_hidden']}")
    lines.append("")
    lines.append(report.render_area(audit, "rev"))
    return "\n".join(lines)


@mcp.tool()
@safe
def comment_report() -> str:
    """메모 — 작성자·해결 여부·고아·개인정보."""
    audit = _audit()
    package = _package()
    scan = CM.scan(package)
    lines = [f"메모 {len(scan.comments)}개 · 고아 {len(scan.orphans)} · "
             f"미해결 {len(scan.unresolved)} · commentsExtended {scan.has_extended}"]
    for item in scan.comments[:10]:
        mark = "해결" if item.done else ("미해결" if item.done is False else "상태 없음")
        lines.append(f"· [{item.id}] {item.author}({item.initials}) {mark} — "
                     f"{' '.join(item.text.split())[:80]}")
    lines.append("")
    lines.append(report.render_area(audit, "cmt"))
    return "\n".join(lines)


@mcp.tool()
@safe
def hidden_report() -> str:
    """숨은 텍스트 — vanish·흰 글자·1pt·숨긴 행."""
    audit = _audit()
    data = audit.stats["hidden"]
    lines = [f"숨김 {data['total']}곳 (vanish {data['vanish']} · 흰 글자 {data['white']} · "
             f"1pt {data['tiny']} · specVanish {data['spec_vanish']} · webHidden {data['web_hidden']})",
             f"숨긴 표 행 {data['hidden_rows']} · 머리글 속 숨김 {data['in_header']}"]
    for kind, samples in data["samples"].items():
        if samples:
            lines.append(f"{kind} — " + " / ".join(samples[:3]))
    lines.append("")
    lines.append(report.render_area(audit, "hid"))
    return "\n".join(lines)


@mcp.tool()
@safe
def metadata_report() -> str:
    """문서 속성 — 작성자·회사·서식 경로·rsid·docVars·미리보기."""
    audit = _audit()
    data = audit.stats["metadata"]
    lines = [f"core — {data['core'] or '없음'}",
             f"app — {data['app'] or '없음'}",
             f"custom — {data['custom'] or '없음'}",
             f"rsid {data['rsid']}개 · docVars {data['doc_vars'] or '없음'} · "
             f"미리보기 {data['thumbnail']}"]
    lines.append("")
    lines.append(report.render_area(audit, "meta"))
    return "\n".join(lines)


@mcp.tool()
@safe
def external_report() -> str:
    """바깥 참조 — 외부 관계·로컬 경로·UNC·위험 필드."""
    audit = _audit()
    data = audit.stats["external"]
    lines = [f"외부 관계 {data['external']}개 {data['kinds']}",
             f"하이퍼링크 {data['hyperlinks']}개 (사설 {len(data['local_paths'])}곳)",
             f"로컬 경로 — {' / '.join(data['local_paths'][:4]) or '없음'}",
             f"UNC 경로 — {' / '.join(data['unc_paths'][:3]) or '없음'}",
             f"필드 — {' / '.join(data['fields'][:4]) or '없음'}"]
    lines.append("")
    lines.append(report.render_area(audit, "ext"))
    return "\n".join(lines)


@mcp.tool()
@safe
def media_report() -> str:
    """사진 — 쓰지 않는 그림·촬영 정보·크기·이름."""
    audit = _audit()
    data = audit.stats["media"]
    lines = [f"media {data['files']}개 · {data['bytes'] / 1024:.0f}KB "
             f"(참조 {data['referenced']} · 고아 {len(data['orphans'])} · "
             f"고아 {data['orphan_bytes'] / 1024:.0f}KB)",
             f"촬영 정보 {len(data['exif'])}개 · 큰 그림 {len(data['huge'])} · "
             f"EMF/WMF {len(data['vectors'])} · 이름 {len(data['personal'])}"]
    if data["orphans"]:
        lines.append("고아 — " + " / ".join(data["orphans"][:4]))
    lines.append("")
    lines.append(report.render_area(audit, "media"))
    return "\n".join(lines)


@mcp.tool()
@safe
def access_report() -> str:
    """접근성 — 대체 텍스트·제목·표 머리글·링크 글자·언어."""
    audit = _audit()
    data = audit.stats["access"]
    lines = [f"문단 {data['paragraphs']} · 제목 {data['headings']} · 그림 {data['images']} "
             f"(대체 텍스트 없음 {data['images_without_alt']})",
             f"표 {data['tables']} (머리글 없음 {data['tables_without_header']}) · "
             f"'여기' 링크 {len(data['vague_links'])} · 글자 없는 링크 {data['empty_links']} · "
             f"언어 {data['lang'] or '없음'}"]
    lines.append("")
    lines.append(report.render_area(audit, "a11y"))
    return "\n".join(lines)


@mcp.tool()
@safe
def pii_report() -> str:
    """개인정보 — 형태별 개수와 가린 값만."""
    audit = _audit()
    data = audit.stats["pii"]
    lines = [f"본문 개인정보 — {data or '없음'}"]
    lines.append("")
    lines.append(report.render_area(audit, "pii"))
    return "\n".join(lines)


@mcp.tool()
@safe
def structure_report() -> str:
    """패키지 — 파트·중복·Content Types·깨진 XML·매크로·OLE."""
    audit = _audit()
    data = audit.stats["structure"]
    lines = [f"파트 {data['parts']} · {data['size'] / 1024:.0f}KB · Word 패키지 {data['is_word']}",
             f"중복 {len(data['duplicates'])} · 없는 파트 {len(data['missing_parts'])} · "
             f"미등록 파트 {len(data['unlisted_parts'])} · 깨진 XML {len(data['broken_xml'])}",
             f"매크로 {data['vba']} · OLE {len(data['ole'])} · ActiveX {len(data['activex'])} · "
             f"서명 {data['signature']} · 보호 {data['protection'] or '없음'}"]
    lines.append("")
    lines.append(report.render_area(audit, "pkg"))
    return "\n".join(lines)


@mcp.tool()
@safe
def find_text(needle: str, limit: int = 10) -> str:
    """본문·머리글·메모에서 글자를 찾는다 — 어느 파트 어느 문단인지."""
    package = _package()
    hits = 0
    lines: list[str] = []
    for part, text in ooxml.text_lines(package):
        if needle and needle.lower() in text.lower():
            hits += 1
            if len(lines) < limit:
                lines.append(f"· [{part}] {text[:120]}")
    for item in CM.scan(package).comments:
        if needle and needle.lower() in item.text.lower():
            hits += 1
            if len(lines) < limit:
                lines.append(f"· [메모 {item.id}] {' '.join(item.text.split())[:120]}")
    if not hits:
        return f"'{needle}' 를 찾지 못했습니다 (보이는 글자와 메모 기준)"
    return f"'{needle}' {hits}곳\n" + "\n".join(lines)


@mcp.tool()
@safe
def clean_document(output: str, title: str = "", strip_white: bool = False) -> str:
    """기록·메모·숨은 글자·속성·바깥 참조를 지운 새 DOCX 를 쓴다. 원본은 두고 다시 잰다."""
    audit = _audit()
    if audit.package is None:
        raise ValueError(f"이 문서를 읽지 못했습니다: {audit.open_error}")
    root = _root()
    candidate = Path(output).expanduser()
    if root and not candidate.is_absolute():
        candidate = root / candidate
    target = candidate.resolve()
    if target == audit.path.resolve():
        raise ValueError("원본과 같은 경로에는 쓸 수 없습니다 — 새 파일 이름을 주세요")
    if root:
        try:
            target.relative_to(root)
        except ValueError:
            raise ValueError(f"{output} 는 DOCX_GUARD_DIR 밖입니다")
    result = CL.clean(audit.path, target, title=title, strip_white=strip_white)
    lines = [f"전 {result.before.score}/100 {result.before.verdict} → "
             f"후 {result.after.score}/100 {result.after.verdict}",
             f"고친 것 {len(result.actions)}가지 · 사라진 규칙 {len(result.removed_rules)} · "
             f"남은 규칙 {len(result.stayed_rules)}"]
    lines.extend(f"· {action}" for action in result.actions)
    remaining = [item for item in result.after.findings if item.severity != "info"]
    if remaining:
        lines.append("")
        lines.append("남은 것 — 사람이 정해야 한다")
        lines.append(report.render_findings(remaining, limit=12))
    lines.append("")
    lines.append(f"새 파일: {result.output}")
    _STATE["audit"] = result.after
    return "\n".join(lines)


@mcp.tool()
@safe
def compare_documents(other: str) -> str:
    """지금 연 문서와 다른 문서를 규칙 단위로 맞댄다."""
    left = _audit()
    right = B.audit_file(_resolve(other))
    return report.render_compare(left, right)


@mcp.tool()
@safe
def rule_catalog(area: str = "") -> str:
    """규칙 카탈로그 — 무엇을, 왜, 어떻게 고치는지."""
    if area and area not in rules.AREA_ORDER:
        raise ValueError(f"영역은 {', '.join(rules.AREA_ORDER)} 중 하나입니다")
    return report.render_catalog(area or None)


@mcp.tool()
@safe
def explain_rule(rule: str) -> str:
    """규칙 하나의 이유와 고치는 법, 걸리지 않은 문서의 기준."""
    spec = rules.RULES.get(rule)
    if spec is None:
        near = [key for key in rules.RULES if rule and rule.split("-")[0] in key]
        raise ValueError(f"'{rule}' 규칙이 없습니다" + (f" — 비슷한 것: {', '.join(near[:6])}"
                                                       if near else ""))
    return (f"[{spec.rule}] {spec.title}\n"
            f"심각도 {spec.severity} · 영역 {spec.area}\n"
            f"왜 — {spec.why}\n"
            f"고치기 — {spec.fix}\n"
            f"기준 — {spec.ok}")


@mcp.tool()
@safe
def overview() -> str:
    """이 도구가 무엇을 보고 무엇을 보지 않는지."""
    total = len(rules.RULES)
    per_area = rules.area_counts([])
    from collections import Counter
    counts = Counter(rule.area for rule in rules.catalog())
    lines = [
        "docx-guard — 제출 전에 DOCX 안을 읽는다",
        f"규칙 {total}종 · 툴 18개 · 영역 10개",
        "영역 — " + ", ".join(f"{rules.AREA_TITLE[area].split(' — ')[0]}({counts[area]})"
                              for area in rules.AREA_ORDER),
        "",
        "읽는 것 — 변경 기록(w:ins/w:del/w:delText) · 메모(작성자·해결·고아) · 숨은 글자 · "
        "문서 속성 · 바깥 참조(관계·필드·로컬 경로) · 매크로·OLE · 개인정보 형태 · "
        "사진(고아·촬영 정보) · 패키지 구조 · 접근성",
        "하지 않는 것 — 원본 수정 · 매크로 실행 · OLE 안쪽 열기 · PDF 변환 후 모양 · "
        "이미지 속 글자(OCR) · 얼굴",
        "",
        "한계 — " + B.LIMITS,
    ]
    del per_area
    return "\n".join(lines)


def main() -> int:
    mcp.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
