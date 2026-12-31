"""존 모델과 마스터 파일 파서 — 지시어($ORIGIN·$TTL…)와 레코드를 읽는다."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import names
from .finding import Finding
from .lexer import Token, lex
from .rdata import (INT32_MAX, canonical_type, parse_rdata, parse_ttl_value)

CLASSES = {"IN", "CH", "HS", "CS"}
CLASS_LIKE = CLASSES | {"ANY", "NONE"}  # ANY·NONE 은 메타 클래스라 존 데이터에 못 쓴다
EMPTY_RDATA_TYPES = {"APL"}  # 빈 RDATA 가 정당한 타입 (RFC 3123)
_TTL_LIKE = re.compile(r"\d+[A-Za-z]+$")
INT32_LIMIT = INT32_MAX
TTL_MAX = 2**31 - 1  # RFC 2181: TTL 은 부호 있는 31비트


@dataclass
class Record:
    owner: str
    owner_raw: str
    ttl: int | None
    ttl_raw: str | None
    ttl_explicit: bool
    ttl_inherited: bool
    cls: str
    rtype: str
    data: dict
    rdata_text: str
    rdata_raw: str
    line: int
    checked: bool = True
    type_raw: str = ""
    cls_raw: str = ""
    name_tokens: list[str] = field(default_factory=list)
    digits: dict = field(default_factory=dict)
    broken: bool = False
    ttl_assumed: bool = False  # TTL 이 없어 SOA minimum 을 썼다

    def key(self) -> tuple:
        return (self.owner, self.rtype, self.rdata_text)


@dataclass
class Directive:
    name: str
    args: list[str]
    line: int
    value: str | None = None


@dataclass
class Zone:
    name: str
    text: str
    origin: str = "."
    explicit_origin: str | None = None
    apex: str = "."
    default_ttl: int | None = None
    records: list[Record] = field(default_factory=list)
    directives: list[Directive] = field(default_factory=list)
    issues: list[Finding] = field(default_factory=list)
    has_ttl_directive: bool = False
    has_origin_directive: bool = False
    has_include: bool = False
    has_generate: bool = False

    def by_owner(self) -> dict[str, list[Record]]:
        out: dict[str, list[Record]] = {}
        for rec in self.records:
            out.setdefault(rec.owner, []).append(rec)
        return out

    def by_owner_type(self) -> dict[tuple[str, str], list[Record]]:
        out: dict[tuple[str, str], list[Record]] = {}
        for rec in self.records:
            out.setdefault((rec.owner, rec.rtype), []).append(rec)
        return out

    def of_type(self, rtype: str) -> list[Record]:
        return [r for r in self.records if r.rtype == rtype]

    def has_syntax_errors(self) -> bool:
        return any(f.severity == "block" and f.rule.startswith("syntax-") for f in self.issues)


def _is_ttl_token(text: str) -> bool:
    """TTL 자리로 보이는 토큰 — 숫자, 또는 숫자+단위(1h·1w2d). 단위가 틀리면 syntax-ttl-token 으로 잡힌다."""
    return parse_ttl_value(text) is not None or bool(_TTL_LIKE.match(text))


def parse_zone(text: str, name: str = "inline.zone", origin: str | None = None) -> Zone:
    zone = Zone(name=name, text=text)
    explicit = names.normalize_absolute(origin) if origin else None
    zone.explicit_origin = explicit
    current_origin: str | None = explicit
    first_origin_dir: str | None = None

    lexed = lex(text)
    for li in lexed.issues:
        zone.issues.append(Finding(rule=li.rule, file=name, detail=li.detail, line=li.line))

    default_ttl: int | None = None
    ttl_directive_seen = False
    origin_directive_seen = False
    last_owner: str | None = None
    last_ttl: int | None = None
    any_ttl_on_record = False
    missing_ttl = 0
    missing_ttl_line = 0

    def issue(rule: str, detail: str, line: int, owner: str | None = None) -> None:
        zone.issues.append(Finding(rule=rule, file=name, detail=detail, line=line, owner=owner))

    for ll in lexed.lines:
        toks: list[Token] = ll.tokens
        if not toks:
            continue
        first = toks[0]
        if not first.quoted and first.text.startswith("$"):
            dname = first.text.upper()
            args = [t.text for t in toks[1:]]
            line = ll.start_line
            if dname == "$ORIGIN":
                if len(args) != 1:
                    issue("file-origin-arg-count", f"$ORIGIN 인자 {len(args)}개", line)
                else:
                    raw = args[0]
                    if not names.is_absolute(raw):
                        issue("file-origin-not-absolute", f"$ORIGIN {raw}", line)
                    try:
                        resolved = names.to_absolute(raw, current_origin or ".")
                    except names.NameError_ as exc:
                        issue("file-origin-invalid", f"$ORIGIN {raw}: {exc}", line)
                        continue
                    bad = [x for x in names.validate_name(resolved)
                           if x[0] in ("name-empty-label", "name-label-illegal-char", "name-label-too-long",
                                       "name-too-long")]
                    if bad:
                        issue("file-origin-invalid", f"$ORIGIN {raw} → {resolved}: {bad[0][1]}", line)
                        continue
                    if origin_directive_seen and resolved != current_origin:
                        issue("file-origin-redefined", f"$ORIGIN {current_origin} → {resolved}", line)
                    current_origin = resolved
                    if first_origin_dir is None:
                        first_origin_dir = resolved
                    origin_directive_seen = True
                    zone.has_origin_directive = True
                    zone.directives.append(Directive("$ORIGIN", args, line, resolved))
            elif dname == "$TTL":
                if len(args) != 1:
                    issue("file-ttl-arg-count", f"$TTL 인자 {len(args)}개", line)
                else:
                    val = parse_ttl_value(args[0])
                    if val is None:
                        issue("file-ttl-invalid", f"$TTL {args[0]}", line)
                    elif val > TTL_MAX:
                        issue("ttl-overflow", f"$TTL {val} > 2^31-1", line)
                    else:
                        if ttl_directive_seen and val != default_ttl:
                            issue("file-ttl-redefined", f"$TTL {default_ttl} → {val}", line)
                        default_ttl = val
                        ttl_directive_seen = True
                        zone.has_ttl_directive = True
                        zone.directives.append(Directive("$TTL", args, line, str(val)))
            elif dname == "$INCLUDE":
                zone.has_include = True
                issue("file-include-hold", f"$INCLUDE {' '.join(args)}", line)
                zone.directives.append(Directive("$INCLUDE", args, line))
            elif dname == "$GENERATE":
                zone.has_generate = True
                issue("file-generate-hold", f"$GENERATE {' '.join(args[:3])}", line)
                zone.directives.append(Directive("$GENERATE", args, line))
            else:
                issue("file-directive-unknown", f"'{first.text}'", line)
            continue

        line = ll.start_line
        if ll.indented:
            if last_owner is None:
                issue("syntax-owner-missing", "들여쓰기 레코드앞에 owner 가 없다",
                      line, None)
                continue
            owner = last_owner
            owner_raw = last_owner
            rest = list(toks)
        else:
            owner_raw = toks[0].text
            rest = list(toks[1:])
            base = current_origin or "."
            try:
                owner = names.to_absolute(owner_raw, base)
            except names.NameError_ as exc:
                issue("syntax-owner-name-invalid", f"owner '{owner_raw}': {exc}", line)
                continue

        # TTL·CLASS (순서 무관, 각각 하나)
        idx = 0
        ttl_tok: Token | None = None
        cls_tok: Token | None = None
        while idx < len(rest):
            tok = rest[idx]
            if not tok.quoted and cls_tok is None and tok.text.upper() in CLASS_LIKE:
                cls_tok = tok
                idx += 1
                continue
            if not tok.quoted and ttl_tok is None and _is_ttl_token(tok.text):
                ttl_tok = tok
                idx += 1
                continue
            break
        if idx >= len(rest):
            issue("syntax-type-unknown", f"'{owner_raw}' 레코드에 타입 토큰이 없다", line, owner)
            continue
        type_tok = rest[idx]
        idx += 1
        rtype = canonical_type(type_tok.text) if not type_tok.quoted else None
        if rtype is None:
            issue("syntax-type-unknown", f"'{type_tok.text}'", line, owner)
            continue
        if type_tok.text != type_tok.text.upper():
            pass  # 규칙은 lint 에서 본다(type_raw 보관)
        cls = "IN"
        cls_raw = ""
        if cls_tok is not None:
            cls_raw = cls_tok.text
            if cls_raw.upper() not in CLASSES:
                issue("syntax-class-unknown", f"'{cls_raw}'", line, owner)
            cls = cls_raw.upper()

        rdata_toks = rest[idx:]
        if not rdata_toks and rtype not in EMPTY_RDATA_TYPES:
            issue("syntax-rdata-missing", f"{rtype} RDATA 없음", line, owner)
            continue
        rdata_texts = [t.text for t in rdata_toks]
        quoted = [t.quoted for t in rdata_toks]
        parsed = parse_rdata(rtype, rdata_texts, current_origin or ".", quoted)
        for (rule, detail) in parsed.issues:
            issue(rule, detail, line, owner)
        if not parsed.ok:
            # 문법이 깨진 레코드는 이후 규칙에서 빼지 않고 그대로 남긴다(스코어는 block 이 이미 낮춤)
            pass

        # TTL 확정
        ttl: int | None = None
        ttl_raw: str | None = None
        ttl_explicit = ttl_tok is not None
        ttl_inherited = False
        if ttl_tok is not None:
            ttl_raw = ttl_tok.text
            val = parse_ttl_value(ttl_tok.text)
            if val is None:
                issue("syntax-ttl-token", f"TTL '{ttl_tok.text}'", line, owner)
                ttl_explicit = False
            elif val > TTL_MAX:
                issue("ttl-overflow", f"TTL {val} > 2^31-1", line, owner)
                ttl = val
                last_ttl = val
            else:
                ttl = val
                last_ttl = val
                any_ttl_on_record = True
        if ttl is None and not (ttl_explicit and ttl_raw is not None):
            if default_ttl is not None:
                ttl = default_ttl
            elif last_ttl is not None:
                ttl = last_ttl
                ttl_inherited = True
            else:
                missing_ttl += 1
                if not missing_ttl_line:
                    missing_ttl_line = line
        elif ttl is None and ttl_explicit and ttl_raw is not None:
            # TTL 토큰이 있었지만 형식이 틀렸다 — 이미 syntax-ttl-token
            ttl = default_ttl

        rec = Record(
            owner=owner, owner_raw=owner_raw, ttl=ttl, ttl_raw=ttl_raw,
            ttl_explicit=ttl_explicit, ttl_inherited=ttl_inherited, cls=cls, rtype=rtype,
            data=parsed.data, rdata_text=parsed.text, rdata_raw=" ".join(rdata_texts),
            line=line, checked=parsed.checked, type_raw=type_tok.text, cls_raw=cls_raw,
            name_tokens=list(parsed.name_tokens),
            digits={k: v for k, v in parsed.data.items() if isinstance(v, int)},
            broken=not parsed.ok,
        )
        zone.records.append(rec)
        last_owner = owner

    # 존의 origin·apex — origin 인자 > 첫 $ORIGIN > SOA owner(추정)
    soa_records = [r for r in zone.records if r.rtype == "SOA"]
    if explicit is not None:
        zone.origin = explicit
    elif first_origin_dir is not None:
        zone.origin = first_origin_dir
    elif soa_records:
        zone.origin = soa_records[0].owner
    else:
        zone.origin = "."
    if explicit is not None:
        zone.apex = explicit
    elif first_origin_dir is not None:
        zone.apex = first_origin_dir
    elif soa_records:
        zone.apex = soa_records[0].owner
    else:
        zone.apex = zone.origin
    zone.default_ttl = default_ttl
    if missing_ttl:
        zone.issues.append(Finding(rule="ttl-missing-no-default", file=name,
                                   detail=f"TTL 도 $TTL 도 없는 레코드 {missing_ttl}개 — SOA minimum 에 기대게 된다",
                                   line=missing_ttl_line))
        if soa_records and soa_records[0].data.get("minimum"):
            minimum = soa_records[0].data["minimum"]
            for rec in zone.records:
                if rec.ttl is None:
                    rec.ttl = minimum
                    rec.ttl_assumed = True
    if not origin_directive_seen and explicit is None:
        zone.issues.append(Finding(rule="file-no-origin-directive", file=name,
                                   detail="origin 인자도 $ORIGIN 도 없다", line=1))
    if not ttl_directive_seen and not any_ttl_on_record and zone.records:
        zone.issues.append(Finding(rule="file-no-ttl-directive", file=name,
                                   detail="$TTL 도 레코드 TTL 도 없다", line=1))
    elif not ttl_directive_seen:
        zone.issues.append(Finding(rule="file-no-ttl-directive", file=name,
                                   detail="$TTL 지시어 없이 레코드 TTL 로만 적었다", line=1))
    if not zone.records and not zone.has_include and not zone.has_generate:
        zone.issues.append(Finding(rule="file-empty", file=name, detail="레코드 0개", line=1))
    # BIND 처럼 존 origin 을 상대 이름의 기준으로 쓴다 — $ORIGIN 도 origin 인자도 없으면
    # SOA owner(apex)를 찾은 뒤 그 origin 으로 한 번 더 읽는다.
    if origin is None and not origin_directive_seen and zone.apex != ".":
        again = parse_zone(text, name=name, origin=zone.apex)
        return again
    return zone


def load_text(text: str, name: str = "inline.zone", origin: str | None = None) -> Zone:
    return parse_zone(text, name=name, origin=origin)


def load_file(path: str | Path, origin: str | None = None) -> Zone:
    p = Path(path)
    text = p.read_text(encoding="utf-8", errors="replace")
    return parse_zone(text, name=str(p.name), origin=origin)
