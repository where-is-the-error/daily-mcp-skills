"""PEM 울타리 읽기 — 여러 CERTIFICATE 블록, 라벨, base64, 블록 밖의 글자까지.

인증서 뿐 아니라 `PRIVATE KEY` 블록이 섞였는지도 본다(그건 배포되면 안 된다).
PEM 이 아니라 DER 바이너리 하나로 들어오면 그 사실을 표시하고 통과시킨다.
"""

from __future__ import annotations

import base64
import binascii
import re
from dataclasses import dataclass, field

PRIVATE_KEY_LABELS = {
    "PRIVATE KEY", "RSA PRIVATE KEY", "EC PRIVATE KEY", "DSA PRIVATE KEY",
    "ENCRYPTED PRIVATE KEY", "OPENSSH PRIVATE KEY", "PGP PRIVATE KEY BLOCK",
}
CERT_LABELS = {"CERTIFICATE", "X509 CERTIFICATE", "TRUSTED CERTIFICATE"}
_BEGIN = re.compile(r"^-----BEGIN ([A-Z0-9][A-Z0-9 ]*)-----\s*$")
_END = re.compile(r"^-----END ([A-Z0-9][A-Z0-9 ]*)-----\s*$")


@dataclass
class PemIssue:
    code: str
    message: str
    line: int = 0
    index: int | None = None  # 블록 번호 (0부터)


@dataclass
class PemBlock:
    index: int
    label: str
    end_label: str
    start_line: int
    end_line: int
    body: str
    der: bytes | None
    error: str | None
    b64_lines: int
    has_padding: bool

    @property
    def is_certificate(self) -> bool:
        return self.label in CERT_LABELS

    @property
    def is_private_key(self) -> bool:
        return "PRIVATE KEY" in self.label or self.label == "PGP PRIVATE KEY BLOCK"


@dataclass
class PemStats:
    bytes: int = 0
    crlf_lines: int = 0
    lf_lines: int = 0
    cr_only_lines: int = 0
    has_bom: bool = False
    ends_with_newline: bool = True
    blank_lines_between: int = 0
    max_line_len: int = 0
    lines: int = 0
    leading_text: bool = False
    trailing_text: bool = False
    trailing_bytes: int = 0
    der_input: bool = False
    non_ascii_outside: int = 0


@dataclass
class PemDocument:
    raw: bytes
    text: str
    blocks: list[PemBlock] = field(default_factory=list)
    issues: list[PemIssue] = field(default_factory=list)
    stats: PemStats = field(default_factory=PemStats)
    der_candidate: bytes | None = None

    def cert_blocks(self) -> list[PemBlock]:
        return [b for b in self.blocks if b.is_certificate]


def encode_pem(der: bytes, label: str = "CERTIFICATE") -> str:
    b64 = base64.b64encode(der).decode("ascii")
    lines = [b64[i:i + 64] for i in range(0, len(b64), 64)]
    return f"-----BEGIN {label}-----\n" + "\n".join(lines) + f"\n-----END {label}-----\n"


def _decode_b64(body: str) -> tuple[bytes | None, str | None]:
    compact = "".join(body.split())
    if not compact:
        return None, None
    if len(compact) % 4 != 0:
        return None, f"base64 길이 {len(compact)} 가 4의 배수가 아님"
    try:
        return base64.b64decode(compact.encode("ascii"), validate=True), None
    except (binascii.Error, UnicodeEncodeError, ValueError) as exc:
        return None, f"base64 디코드 실패: {exc}"


def parse_pem(data: bytes | str) -> PemDocument:
    """PEM 텍스트(또는 DER 바이너리)를 읽는다."""
    raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
    stats = PemStats(bytes=len(raw))
    issues: list[PemIssue] = []

    if not raw:
        issues.append(PemIssue("pem-empty", "파일이 비어 있습니다"))
        return PemDocument(raw=raw, text="", issues=issues, stats=stats)

    has_bom = raw.startswith(b"\xef\xbb\xbf")
    stats.has_bom = has_bom
    body_bytes = raw[3:] if has_bom else raw
    stats.ends_with_newline = body_bytes.endswith(b"\n") or body_bytes.endswith(b"\r")
    if has_bom:
        issues.append(PemIssue("pem-bom", "UTF-8 BOM 이 앞에 붙어 있습니다"))
    if b"-----" not in body_bytes and body_bytes[:1] == b"\x30":
        stats.der_input = True
        try:
            text = body_bytes.decode("utf-8", errors="replace")
        except Exception:  # pragma: no cover
            text = ""
        return PemDocument(raw=raw, text=text, issues=issues, stats=stats, der_candidate=body_bytes)

    # 줄 나누기: CRLF · LF · CR 를 세어 둔다.
    stats.crlf_lines = body_bytes.count(b"\r\n")
    stats.lf_lines = body_bytes.count(b"\n") - stats.crlf_lines
    stats.cr_only_lines = body_bytes.count(b"\r") - stats.crlf_lines
    stats.lines = stats.crlf_lines + stats.lf_lines + stats.cr_only_lines \
        + (0 if stats.ends_with_newline else 1)

    try:
        text = body_bytes.decode("utf-8")
    except UnicodeDecodeError:
        # PEM 울타리가 없고 0x30 으로 시작하면 DER 인증서 하나로 본다.
        if body_bytes[:1] == b"\x30":
            stats.der_input = True
            return PemDocument(raw=raw, text="", issues=issues, stats=stats, der_candidate=body_bytes)
        text = body_bytes.decode("latin-1")
        issues.append(PemIssue("pem-invalid-base64", "UTF-8 로 읽을 수 없는 바이트가 있습니다"))

    if text.startswith("\ufeff"):
        text = text[1:]

    lines = text.splitlines()
    blocks: list[PemBlock] = []
    index = 0
    current: dict | None = None
    outside: list[tuple[int, str]] = []
    block_lines: set[int] = set()

    for lineno, line in enumerate(lines, start=1):
        stats.max_line_len = max(stats.max_line_len, len(line))
        begin = _BEGIN.match(line)
        end = _END.match(line)
        if current is None:
            if begin:
                current = {"label": begin.group(1), "start": lineno, "body": []}
                block_lines.add(lineno)
            elif end:
                issues.append(PemIssue("pem-mismatched-label",
                                       f"BEGIN 없이 END {end.group(1)} 가 나왔습니다", lineno))
                block_lines.add(lineno)
            else:
                outside.append((lineno, line))
                block_lines.add(lineno)
            continue
        if end:
            block_lines.add(lineno)
            end_label = end.group(1)
            body = "\n".join(current["body"])
            der, error = _decode_b64(body)
            compact = "".join(body.split())
            block = PemBlock(index=index, label=current["label"], end_label=end_label,
                             start_line=current["start"], end_line=lineno, body=body,
                             der=der, error=error, b64_lines=len(current["body"]),
                             has_padding=compact.endswith("="))
            blocks.append(block)
            if end_label != current["label"]:
                issues.append(PemIssue("pem-mismatched-label",
                                       f"BEGIN {current['label']} / END {end_label} 라벨이 다릅니다",
                                       lineno, index))
            if error is not None:
                issues.append(PemIssue("pem-invalid-base64", error, lineno, index))
            elif not der:
                issues.append(PemIssue("pem-empty-block", "블록 내용이 비었습니다", lineno, index))
            index += 1
            current = None
            continue
        if begin:
            # 닫히지 않은 블록 안에서 새 BEGIN 이 나왔다.
            issues.append(PemIssue("pem-unclosed-block",
                                   f"{current['start']}번째 줄 BEGIN {current['label']} 가 닫히지 않았습니다",
                                   current["start"], index))
            blocks.append(PemBlock(index=index, label=current["label"], end_label="",
                                   start_line=current["start"], end_line=lineno - 1,
                                   body="\n".join(current["body"]), der=None,
                                   error="닫히지 않은 블록", b64_lines=len(current["body"]),
                                   has_padding=False))
            index += 1
            current = {"label": begin.group(1), "start": lineno, "body": []}
            block_lines.add(lineno)
            continue
        block_lines.add(lineno)
        current["body"].append(line)

    if current is not None:
        issues.append(PemIssue("pem-unclosed-block",
                               f"{current['start']}번째 줄 BEGIN {current['label']} 가 닫히지 않았습니다",
                               current["start"], index))
        blocks.append(PemBlock(index=index, label=current["label"], end_label="",
                               start_line=current["start"], end_line=len(lines),
                               body="\n".join(current["body"]), der=None,
                               error="닫히지 않은 블록", b64_lines=len(current["body"]),
                               has_padding=False))

    # 블록 바깥의 글자(안내문·주석·쓰레기)를 센다.
    leading = [t for t in outside if t[1].strip()]
    if not blocks and not leading and body_bytes[:1] == b"\x30":
        stats.der_input = True
        return PemDocument(raw=raw, text=text, issues=issues, stats=stats,
                           der_candidate=body_bytes)

    if leading:
        first_block_line = blocks[0].start_line if blocks else 10 ** 9
        before = [t for t in leading if t[0] < first_block_line]
        after = [t for t in leading if t[0] > (blocks[-1].end_line if blocks else 0)]
        if before:
            stats.leading_text = True
        if after:
            stats.trailing_text = True
            stats.trailing_bytes = sum(len(t[1].strip().encode("utf-8")) for t in after)
            issues.append(PemIssue("pem-trailing-garbage",
                                   f"블록 뒤에 인증서가 아닌 글자 {len(after)}줄({stats.trailing_bytes}B)이 있습니다",
                                   after[0][0]))
        if not before and after and not blocks:
            issues.append(PemIssue("pem-no-certificate", "PEM 블록이 없습니다"))
        elif before:
            issues.append(PemIssue("pem-leading-text",
                                   f"첫 블록 앞에 글자 {len(before)}줄이 있습니다", before[0][0]))
        non_ascii = sum(1 for t in leading for ch in t[1] if ord(ch) > 127)
        stats.non_ascii_outside = non_ascii
    stats.blank_lines_between = sum(1 for t in outside if not t[1].strip()
                                    and blocks and blocks[0].start_line < t[0] < blocks[-1].end_line)

    if blocks and stats.crlf_lines:
        issues.append(PemIssue("pem-crlf", f"CRLF 줄바꿈 {stats.crlf_lines}줄 (동작에는 문제 없음)"))
    if blocks and not stats.ends_with_newline:
        issues.append(PemIssue("pem-no-trailing-newline", "마지막에 줄바꿈이 없습니다"))

    for block in blocks:
        if block.is_private_key:
            issues.append(PemIssue("private-key-in-bundle",
                                   f"{block.label} 블록이 번들에 들어 있습니다 — 절대 배포하면 안 됩니다",
                                   block.start_line, block.index))
        elif not block.is_certificate:
            issues.append(PemIssue("pem-unexpected-label",
                                   f"CERTIFICATE 가 아닌 {block.label} 블록이 있습니다",
                                   block.start_line, block.index))

    doc = PemDocument(raw=raw, text=text, blocks=blocks, issues=issues, stats=stats)
    if not blocks and not any(i.code == "pem-empty" for i in issues):
        if not any(i.code in ("pem-mismatched-label", "pem-unclosed-block") for i in issues):
            issues.append(PemIssue("pem-no-certificate", "CERTIFICATE 블록을 찾지 못했습니다"))
    elif blocks and not doc.cert_blocks():
        issues.append(PemIssue("pem-no-certificate", "CERTIFICATE 블록이 하나도 없습니다"))
    return doc
