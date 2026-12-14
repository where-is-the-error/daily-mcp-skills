"""메일 한 통 — 헤더와 MIME 이 어떤 모양인가.

받는 쪽 필터가 보는 것 중 **원문만으로 알 수 있는 것**만 본다. 평판·본문 필터 점수는 모른다.
"""

from __future__ import annotations

import email
import email.policy
import email.utils
import html
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.message import Message
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Iterable

from .dns import Resolver
from .dmarc import org_domain
from .model import Report

EXECUTABLE = {"exe", "scr", "js", "jse", "vbs", "vbe", "bat", "cmd", "com", "pif", "msi",
              "jar", "iso", "img", "hta", "ps1", "lnk"}
DOUBLE_EXT = re.compile(r"\.(pdf|docx?|xlsx?|pptx?|jpg|jpeg|png|txt|zip)\.(exe|scr|js|vbs|bat|cmd|com|pif|msi|jar|iso|hta|ps1|lnk)$", re.I)
RTL_CHARS = "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
DOMAIN_TEXT = re.compile(r"(?<![\w.@-])((?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,24})(?![\w.-])", re.I)
HREF = re.compile(r"""href\s*=\s*["']([^"']+)["']""", re.I)
IMG = re.compile(r"<img\b[^>]*>", re.I)
TAG = re.compile(r"<[^>]+>")
BULK_HEADERS = ("list-id", "list-post", "list-help", "precedence")


class _Anchors(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.items: list[tuple[str, str]] = []
        self._href = ""
        self._text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "a":
            self._href = dict(attrs).get("href") or ""
            self._text = []

    def handle_data(self, data: str) -> None:
        if self._href:
            self._text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self._href:
            self.items.append((" ".join("".join(self._text).split()), self._href))
            self._href, self._text = "", []


def anchors(html_body: str) -> list[tuple[str, str]]:
    parser = _Anchors()
    try:
        parser.feed(html_body)
    except Exception:  # 깨진 HTML — 정규식으로 되돌아간다
        return [(m.group(0), href) for href, m in
                ((match.group(1), match) for match in HREF.finditer(html_body))]
    if parser.items:
        return parser.items
    return [(match.group(0), match.group(1)) for match in HREF.finditer(html_body)]


def visible_text(html_body: str) -> str:
    text = TAG.sub(" ", html_body)
    return " ".join(html.unescape(text).split())


def host_of(url: str) -> str:
    match = re.match(r"^[a-z][a-z0-9+.-]*://([^/?#]+)", url.strip(), re.I)
    host = match.group(1) if match else ""
    host = host.rsplit("@", 1)[-1].split(":", 1)[0]
    return host.strip(".").lower()


class MessageError(ValueError):
    pass


@dataclass
class ParsedMessage:
    path: str
    raw: bytes
    msg: Message
    headers: list[tuple[str, str]] = field(default_factory=list)

    @property
    def size(self) -> int:
        return len(self.raw)

    def values(self, name: str) -> list[str]:
        name = name.lower()
        return [value for key, value in self.headers if key.lower() == name]

    def one(self, name: str) -> str:
        values = self.values(name)
        return values[0] if values else ""

    def header_values(self, name: str) -> list[str]:
        """정책이 디코드한 값(RFC 2047 등) — 사람이 읽는 글자."""
        return [str(value) for value in self.msg.get_all(name, [])]

    def header(self, name: str) -> str:
        values = self.header_values(name)
        return values[0] if values else ""

    def body_parts(self) -> list[Message]:
        return [part for part in self.msg.walk() if not part.is_multipart()
                and part.get_content_disposition() != "attachment"]

    def part_of(self, subtype: str) -> Message | None:
        for part in self.body_parts():
            if part.get_content_subtype() == subtype:
                return part
        return None

    def decoded(self, part: Message | None) -> str:
        if part is None:
            return ""
        payload = part.get_payload(decode=True)
        if payload is None:
            return str(part.get_payload())
        charset = part.get_content_charset() or "utf-8"
        try:
            return payload.decode(charset, errors="replace")
        except LookupError:
            return payload.decode("utf-8", errors="replace")

    def text(self) -> str:
        return self.decoded(self.part_of("plain"))

    def html(self) -> str:
        return self.decoded(self.part_of("html"))

    def attachments(self) -> list[tuple[str, str, int]]:
        out = []
        for part in self.msg.walk():
            if part.is_multipart():
                continue
            name = part.get_filename() or ""
            if part.get_content_disposition() == "attachment" or name:
                payload = part.get_payload(decode=True) or b""
                out.append((name, part.get_content_type(), len(payload)))
        return out

    def signatures(self) -> list[str]:
        return [value for key, value in self.headers if key.lower() == "dkim-signature"]


def load(path: str | Path) -> ParsedMessage:
    data = Path(path).read_bytes()
    try:
        msg = email.message_from_bytes(data, policy=email.policy.default)
    except Exception as exc:  # 아주 깨진 파일
        raise MessageError(f"{path}: {exc}") from exc
    headers = [(key, str(value)) for key, value in msg.raw_items()]
    return ParsedMessage(path=str(path), raw=data, msg=msg, headers=headers)


def loads(data: bytes, name: str = "<memory>") -> ParsedMessage:
    msg = email.message_from_bytes(data, policy=email.policy.default)
    headers = [(key, str(value)) for key, value in msg.raw_items()]
    return ParsedMessage(path=name, raw=data, msg=msg, headers=headers)


def bulk_reasons(message: ParsedMessage) -> list[str]:
    reasons = []
    for name in BULK_HEADERS:
        if message.header_values(name):
            reasons.append(f"{name}: {message.header(name)}")
    if message.header_values("list-unsubscribe"):
        reasons.append("list-unsubscribe")
    return reasons


def audit(message: ParsedMessage, *, bulk: bool | None = None) -> Report:
    subject_headers = message.header_values("subject")
    report = Report(subject=subject_headers[0] if subject_headers else message.path,
                    kind="message")
    report.facts.update({
        "path": message.path,
        "size": message.size,
        "from": message.header("from"),
        "to": message.header("to"),
        "subject": message.header("subject"),
        "content_type": message.msg.get_content_type(),
        "attachments": [name for name, _type, _size in message.attachments()],
    })

    # ---- 헤더
    senders = message.header_values("from")
    sender_addresses = email.utils.getaddresses(senders) if senders else []
    if not senders:
        report.add("msg-from-missing", "From 헤더가 없다", "From: 없음")
    elif len(senders) > 1:
        report.add("msg-from-multiple", f"From 헤더가 {len(senders)}개다", " / ".join(senders))
    elif len(sender_addresses) > 1 and not message.one("sender"):
        report.add("msg-from-multiple",
                   f"From 에 주소가 {len(sender_addresses)}개인데 Sender 가 없다",
                   senders[0])
    dates = message.header_values("date")
    if not dates:
        report.add("msg-date-missing", "Date 헤더가 없다", "Date: 없음")
    else:
        try:
            when = email.utils.parsedate_to_datetime(dates[0])
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            report.facts["date"] = when.isoformat()
            now = datetime.now(timezone.utc)
            if when > now + timedelta(days=1):
                report.add("msg-date-future", f"Date 가 미래다: {when.isoformat()}", dates[0])
        except (TypeError, ValueError):
            report.add("msg-date-future", f"Date 를 읽을 수 없다: {dates[0]}", dates[0])
    message_ids = message.header_values("message-id")
    from_domain = ""
    if senders:
        _name, address = email.utils.parseaddr(senders[0])
        from_domain = address.rsplit("@", 1)[-1].lower() if "@" in address else ""
        report.facts["from_domain"] = from_domain
        report.facts["from_address"] = address
    if not message_ids:
        report.add("msg-message-id-missing", "Message-ID 가 없다", "Message-ID: 없음")
    else:
        inside = message_ids[0].strip().strip("<>")
        domain = inside.rsplit("@", 1)[-1].lower() if "@" in inside else ""
        if from_domain and domain and org_domain(domain) != org_domain(from_domain):
            report.add("msg-message-id-mismatch",
                       f"Message-ID 도메인 {domain} 이 From {from_domain} 과 다르다",
                       message_ids[0])
    if not subject_headers or not subject_headers[0].strip():
        report.add("msg-subject-missing", "제목이 비어 있다", "Subject: 없음")
    else:
        subject = subject_headers[0]
        if len(subject) > 78:
            report.add("msg-subject-long", f"제목이 {len(subject)}자다", subject[:80])
        letters = [char for char in subject if char.isalpha()]
        upper = sum(1 for char in letters if char.isupper())
        if (letters and upper / len(letters) > 0.7 and len(letters) >= 8) \
                or subject.count("!") >= 3:
            report.add("msg-subject-shout", "제목이 대문자·느낌표 위주다", subject)
    return_path = message.header("return-path")
    report.facts["return_path"] = return_path
    if not return_path:
        report.add("msg-return-path-missing", "Return-Path 가 없다 — 반송을 받을 수 없다",
                   "Return-Path: 없음")
    reply_to = message.header("reply-to")
    if reply_to and from_domain:
        _name, reply_address = email.utils.parseaddr(reply_to)
        reply_domain = reply_address.rsplit("@", 1)[-1].lower() if "@" in reply_address else ""
        if reply_domain and org_domain(reply_domain) != org_domain(from_domain):
            report.add("msg-reply-to-mismatch",
                       f"Reply-To 도메인 {reply_domain} 이 From {from_domain} 과 다르다", reply_to)

    # ---- 본문
    plain = message.part_of("plain")
    html_part = message.part_of("html")
    report.facts["parts"] = [part.get_content_type() for part in message.body_parts()]
    if plain is None:
        report.add("msg-no-plain-text",
                   "text/plain 파트가 없다 — HTML 만 있는 메일이다",
                   ", ".join(report.facts["parts"]) or message.msg.get_content_type())
    else:
        charset = plain.get_content_charset()
        report.facts["charset"] = charset
        if not charset:
            report.add("msg-charset-missing", "text/plain 파트에 charset 이 없다",
                       str(plain.get("Content-Type")))
    body_text = message.text()
    html_body = message.html()
    visible = body_text.strip() or visible_text(html_body)
    report.facts["visible_chars"] = len(visible)
    images = IMG.findall(html_body) + ([body_text] if message.msg.get_content_type().startswith("image/") else [])
    if visible and len(visible) < 100 and images:
        report.add("msg-image-only", f"읽을 수 있는 글자가 {len(visible)}자뿐이고 이미지가 있다",
                   f"이미지 {len(images)}개 · 글자 {len(visible)}자")
    if not visible and images:
        report.add("msg-image-only", "본문에 글자가 없다", f"이미지 {len(images)}개")

    pairs = anchors(html_body)
    report.facts["links"] = len(pairs)
    for text, href in pairs:
        shown = (text or "").strip().lower()
        hosts = DOMAIN_TEXT.findall(shown)
        target_host = host_of(href)
        if hosts and target_host:
            shown_host = hosts[0].lower()
            # 추적 링크(ESP 클릭 도메인)는 글자 도메인이 주소 안에 들어 있다 — 그건 사칭이 아니다.
            if shown_host in href.lower():
                continue
            if org_domain(shown_host) != org_domain(target_host):
                report.add("msg-link-mismatch",
                           f"글자는 `{shown_host}` 인데 주소는 `{target_host}` 로 간다",
                           f"<a href=\"{href}\">{text[:40]}</a>")
                break
    bad_puny = [href for _text, href in pairs if "xn--" in host_of(href)]
    if bad_puny:
        report.add("msg-punycode-link", f"punycode 링크 {len(bad_puny)}개", bad_puny[0])
    insecure = [href for _text, href in pairs if href.lower().startswith("http://")]
    if insecure:
        report.add("msg-insecure-link", f"http 링크 {len(insecure)}개", insecure[0])
    pixels = [tag for tag in IMG.findall(html_body)
              if re.search(r"""width\s*=\s*["']?1["']?""", tag)
              and re.search(r"""height\s*=\s*["']?1["']?""", tag)]
    if pixels:
        report.add("msg-tracking-pixel", f"1×1 추적 픽셀 {len(pixels)}개", pixels[0][:100])

    # ---- 대량 발송
    reasons = bulk_reasons(message)
    is_bulk = bulk if bulk is not None else bool(reasons)
    report.facts.update({"bulk": is_bulk, "bulk_reasons": reasons})
    unsubscribe = message.header_values("list-unsubscribe")
    if is_bulk and not unsubscribe:
        report.add("msg-list-unsubscribe-missing",
                   "대량 메일인데 List-Unsubscribe 가 없다", " · ".join(reasons) or "bulk 로 지정됨")
    elif unsubscribe:
        header = unsubscribe[0]
        one_click = any("one-click" in value.lower()
                        for value in message.values("list-unsubscribe-post"))
        https = "https://" in header.lower()
        if not (https and one_click):
            report.add("msg-list-unsubscribe-no-oneclick",
                       "List-Unsubscribe 가 원클릭이 아니다"
                       f"({'https 없음' if not https else ''}{', ' if not https and not one_click else ''}"
                       f"{'One-Click 헤더 없음' if not one_click else ''})",
                       header[:120])

    # ---- 첨부
    for name, _ctype, _size in message.attachments():
        lowered = name.lower()
        if any(lowered.endswith("." + ext) for ext in EXECUTABLE):
            report.add("msg-attachment-executable", f"실행 파일 첨부: {name}", name)
        if DOUBLE_EXT.search(lowered):
            report.add("msg-attachment-double-ext", f"확장자가 두 개: {name}", name)
        if any(char in name for char in RTL_CHARS):
            report.add("msg-attachment-rtl", f"첨부 이름에 방향 제어 문자: {name!r}", name)
    return report


def summary(report: Report) -> str:
    facts = report.facts
    return (f"{facts.get('size', 0):,}바이트 · {facts.get('content_type', '?')} · "
            f"링크 {facts.get('links', 0)}개 · 첨부 {len(facts.get('attachments', []))}개")


def audit_file(path: str | Path, **kwargs: Any) -> Report:
    return audit(load(path), **kwargs)
