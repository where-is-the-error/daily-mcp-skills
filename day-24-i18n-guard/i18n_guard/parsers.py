"""번역 파일 읽기 — gettext .po, Apple .xcstrings/.strings, JSON, Flutter .arb.

원본 파일은 절대 고치지 않는다. 읽어서 표로 만들 뿐이다.
"""

from __future__ import annotations

import json
import re
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

from .model import Message, Translation
from .plural import normalize_locale, po_plural_count

_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\", "a": "\a", "b": "\b",
            "f": "\f", "v": "\v"}


def unescape_po(text: str) -> str:
    out: list[str] = []
    i = 0
    while i < len(text):
        char = text[i]
        if char != "\\" or i + 1 >= len(text):
            out.append(char)
            i += 1
            continue
        nxt = text[i + 1]
        if nxt in _ESCAPES:
            out.append(_ESCAPES[nxt])
            i += 2
        elif nxt == "x":
            hex_text = text[i + 2:i + 4]
            if re.fullmatch(r"[0-9A-Fa-f]{1,2}", hex_text):
                out.append(chr(int(hex_text, 16)))
                i += 2 + len(hex_text)
            else:
                out.append("\\")
                i += 1
        elif nxt in "01234567":
            octal = re.match(r"[0-7]{1,3}", text[i + 1:])
            out.append(chr(int(octal.group(0), 8)))
            i += 1 + len(octal.group(0))
        elif nxt == "u" and re.fullmatch(r"[0-9A-Fa-f]{4}", text[i + 2:i + 6]):
            out.append(chr(int(text[i + 2:i + 6], 16)))
            i += 6
        elif nxt == "U" and re.fullmatch(r"[0-9A-Fa-f]{8}", text[i + 2:i + 10]):
            out.append(chr(int(text[i + 2:i + 10], 16)))
            i += 10
        else:
            out.append("\\")
            i += 1
    return "".join(out)


def escape_po(text: str) -> str:
    return (text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
            .replace("\t", "\\t").replace("\r", "\\r"))


def unescape_strings(text: str) -> str:
    return unescape_po(text)


def _decode(data: bytes) -> tuple[str, str, bool]:
    bom = data.startswith(b"\xef\xbb\xbf")
    if bom:
        return data[3:].decode("utf-8"), "utf-8-sig", True
    for encoding in ("utf-8", "cp949", "euc-kr", "utf-16"):
        try:
            return data.decode(encoding), encoding, False
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace"), "utf-8(replace)", False


def read_text(path: Path) -> tuple[str, str, bool]:
    return _decode(path.read_bytes())


@dataclass
class Bundle:
    fmt: str
    locale: str = ""
    locales: list[str] = field(default_factory=list)
    messages: dict[str, Message] = field(default_factory=dict)
    source_locale: str = ""
    source_from_msgid: bool = False
    stats: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    error: str = ""


# --------------------------------------------------------------------------- po


@dataclass
class _PoEntry:
    msgid: str | None = None
    msgctxt: str | None = None
    plural: str | None = None
    msgstr: str = ""
    msgstr_plural: dict[str, str] = field(default_factory=dict)
    flags: set[str] = field(default_factory=set)
    obsolete: bool = False
    header: bool = False


_KEYWORD = re.compile(r'^(msgctxt|msgid_plural|msgid|msgstr(?:\[(\d+)\])?)\s+"(.*)"\s*$')


def parse_po(text: str, locale_hint: str = "") -> Bundle:
    entries: list[_PoEntry] = []
    current = _PoEntry()
    field_name = ""
    field_index = ""
    started = False

    def flush() -> None:
        nonlocal current, field_name, field_index, started
        if started and (current.msgid is not None):
            entries.append(current)
        current = _PoEntry()
        field_name, field_index, started = "", "", False

    for raw in text.splitlines():
        line = raw
        obsolete = False
        if line.startswith("#~"):
            line = line[2:].lstrip()
            obsolete = True
        stripped = line.strip()
        if not stripped:
            flush()
            continue
        if stripped.startswith("#"):
            if stripped.startswith("#,") and not obsolete:
                if current.msgid is not None and field_name.startswith("msgstr"):
                    flush()
                for flag in stripped[2:].split(","):
                    flag = flag.strip()
                    if flag:
                        current.flags.add(flag)
            continue
        match = _KEYWORD.match(stripped)
        if match:
            keyword, index, value = match.group(1), match.group(2) or "", match.group(3)
            if current.obsolete != obsolete and started:
                flush()
            if keyword == "msgid":
                if started and current.msgid is not None:
                    flush()
                started = True
                current.msgid = unescape_po(value)
                current.obsolete = obsolete
            elif keyword == "msgctxt":
                started = True
                current.msgctxt = unescape_po(value)
                current.obsolete = obsolete
            elif keyword == "msgid_plural":
                current.plural = unescape_po(value)
            elif index:
                started = True
                current.msgstr_plural[index] = unescape_po(value)
            else:
                started = True
                current.msgstr = unescape_po(value)
            field_name = keyword
            field_index = index
            continue
        if stripped.startswith('"') and field_name:
            value = stripped[1:stripped.rfind('"')] if stripped.rfind('"') > 0 else stripped[1:]
            decoded = unescape_po(value)
            if field_name == "msgctxt":
                current.msgctxt = (current.msgctxt or "") + decoded
            elif field_name == "msgid":
                current.msgid = (current.msgid or "") + decoded
            elif field_name == "msgid_plural":
                current.plural = (current.plural or "") + decoded
            elif field_index:
                current.msgstr_plural[field_index] = current.msgstr_plural.get(field_index, "") + decoded
            elif field_name == "msgstr":
                current.msgstr += decoded
            continue
        if not obsolete:
            current.flags.add("malformed-line")
    flush()

    header_text = ""
    header_flags: set[str] = set()
    messages: dict[str, Message] = {}
    temp_locale = locale_hint or "_"
    fuzzy = 0
    obsolete_count = 0
    malformed = 0
    untranslated = 0
    max_forms = 0
    plural_forms = None
    language = ""
    for entry in entries:
        if entry.msgid == "" and not entry.msgstr_plural:
            header_text = entry.msgstr
            header_flags = set(entry.flags)
            continue
        if entry.obsolete:
            obsolete_count += 1
            continue
        if "malformed-line" in entry.flags:
            malformed += 1
        if entry.msgid is None:
            continue
        key = entry.msgid if not entry.msgctxt else f"{entry.msgctxt}\u0004{entry.msgid}"
        flags = set()
        if "fuzzy" in entry.flags:
            flags.add("fuzzy")
            fuzzy += 1
        has_plural = bool(entry.msgstr_plural) or entry.plural is not None
        if has_plural:
            plural = dict(entry.msgstr_plural)
            max_forms = max(max_forms, len(plural))
            present = any(v.strip() for v in plural.values())
            translation = Translation(text=None, present=present, flags=flags,
                                      plural=plural, plural_kind="index")
            if not present:
                untranslated += 1
        else:
            present = bool(entry.msgstr.strip())
            translation = Translation(text=entry.msgstr, present=present, flags=flags)
            if not present:
                untranslated += 1
        message = messages.get(key)
        if message is None:
            message = Message(key=entry.msgid, source=entry.msgid,
                              source_plural=entry.plural, context=entry.msgctxt)
            messages[key] = message
        message.translations[temp_locale] = translation

    for line in header_text.splitlines():
        if line.lower().startswith("language:"):
            language = line.split(":", 1)[1].strip()
        if line.lower().startswith("plural-forms:"):
            plural_forms = line.split(":", 1)[1].strip()
    locale = normalize_locale(language or locale_hint)
    for message in messages.values():
        if temp_locale in message.translations and locale != temp_locale:
            message.translations[locale] = message.translations.pop(temp_locale)
    bundle = Bundle(fmt="po", locale=locale, locales=[locale], messages=messages,
                    source_locale="en", source_from_msgid=True,
                    stats={"fuzzy": fuzzy, "obsolete": obsolete_count,
                           "untranslated": untranslated, "malformed": malformed,
                           "max_forms": max_forms,
                           "plural_forms": po_plural_count(plural_forms or "")},
                    notes=[])
    if "fuzzy" in header_flags:
        bundle.notes.append("헤더가 fuzzy")
    if plural_forms is None and any(m.source_plural for m in messages.values()):
        bundle.notes.append("Plural-Forms 헤더가 없습니다")
    return bundle


def po_serialize_entry(msgid: str, msgctxt: str | None = None) -> str:
    lines = []
    if msgctxt:
        lines.append(f'msgctxt "{escape_po(msgctxt)}"')
    lines.append(f'msgid "{escape_po(msgid)}"')
    lines.append('msgstr ""')
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------- xcstrings


def _xc_unit(value) -> tuple[str, str]:
    if not isinstance(value, dict):
        return "", ""
    unit = value.get("stringUnit") or {}
    return unit.get("value", ""), unit.get("state", "") or ""


def parse_xcstrings(text: str, locale_hint: str = "") -> Bundle:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return Bundle(fmt="xcstrings", locale=locale_hint, error=f"JSON 오류: {exc}")
    if not isinstance(data, dict) or "strings" not in data:
        return Bundle(fmt="xcstrings", locale=locale_hint, error="strings 표가 없습니다")
    source = normalize_locale(data.get("sourceLanguage") or "en")
    messages: dict[str, Message] = {}
    notes: list[str] = []
    locales: set[str] = set()
    for key, entry in data.get("strings", {}).items():
        if not isinstance(entry, dict):
            continue
        message = Message(key=key, source=key, origin="xcstrings")
        source_unit = entry.get("stringUnit")
        if source_unit:
            value, state = _xc_unit(entry)
            message.source = value or key
            message.translations[source] = Translation(text=value, present=True, state=state or "translated")
        extraction = entry.get("extractionState")
        if extraction:
            message.metadata["extractionState"] = extraction
        for locale, localization in (entry.get("localizations") or {}).items():
            code = normalize_locale(locale)
            locales.add(code)
            if not isinstance(localization, dict):
                continue
            if "stringUnit" in localization:
                value, state = _xc_unit(localization)
                message.translations[code] = Translation(text=value, present=bool(value.strip()),
                                                         state=state or None)
            elif "variations" in localization:
                variations = localization.get("variations") or {}
                if "plural" in variations:
                    plural: dict[str, str] = {}
                    states: list[str] = []
                    for category, unit in variations["plural"].items():
                        value, state = _xc_unit(unit)
                        plural[category] = value
                        states.append(state)
                    present = any(v.strip() for v in plural.values())
                    message.translations[code] = Translation(
                        text=None, present=present, plural=plural, plural_kind="category",
                        state=_worst_state(states), note="plural")
                elif "device" in variations:
                    units = variations["device"]
                    first = next(iter(units.values()), {})
                    value, state = _xc_unit(first)
                    message.translations[code] = Translation(text=value, present=bool(value.strip()),
                                                             state=state or None, note="device")
                    notes.append(f"{key}: 기기별 변형(device)은 첫 값만 읽음")
                else:
                    notes.append(f"{key}: 모르는 변형 {sorted(variations)}")
            else:
                notes.append(f"{key}/{code}: 읽지 못한 localization 모양")
        if not message.translations:
            message.translations[source] = Translation(text=key, present=True, state="translated")
        elif source not in message.translations:
            message.translations[source] = Translation(text=key, present=True, state="translated")
        if message.translations.get(source) and message.translations[source].text is not None:
            message.source = message.translations[source].text or message.source
        if entry.get("shouldTranslate") is False:
            message.metadata["shouldTranslate"] = False
        source_translation = message.translations.get(source)
        if source_translation and source_translation.plural:
            message.metadata["source_branches"] = dict(source_translation.plural)
            message.source_plural = (source_translation.plural.get("other")
                                     or next(iter(source_translation.plural.values()), ""))
        messages[key] = message
    locales.add(source)
    return Bundle(fmt="xcstrings", locale=source, locales=sorted(locales), messages=messages,
                  source_locale=source, stats={}, notes=notes)


def _worst_state(states: list[str]) -> str | None:
    order = {"new": 0, "needs_review": 1, "translated": 2, "stale": 3}
    found = [s for s in states if s]
    if not found:
        return None
    return min(found, key=lambda s: order.get(s, 9))


# -------------------------------------------------------------------------- json


class _DuplicateCatcher(dict):
    """json object_pairs_hook — 중복 키를 모은다."""

    def __init__(self, pairs):
        super().__init__()
        self.duplicates: list[str] = []
        for key, value in pairs:
            if key in self:
                self.duplicates.append(key)
            self[key] = value


def _flatten(data, prefix: str = "") -> tuple[dict[str, str], list[str], list[str]]:
    flat: dict[str, str] = {}
    duplicates: list[str] = []
    non_strings: list[str] = []

    def walk(value, path: str) -> None:
        if isinstance(value, dict):
            if isinstance(value, _DuplicateCatcher):
                duplicates.extend((path + "." + key) if path else key for key in value.duplicates)
            for key, child in value.items():
                walk(child, f"{path}.{key}" if path else str(key))
        elif isinstance(value, str):
            flat[path] = value
        elif isinstance(value, list):
            non_strings.append(path)
            flat[path] = " ".join(str(item) for item in value if isinstance(item, str))
        else:
            non_strings.append(path)
            flat[path] = json.dumps(value, ensure_ascii=False)

    walk(data, prefix)
    return flat, duplicates, non_strings


def parse_json(text: str, locale_hint: str = "", fmt: str = "json") -> Bundle:
    try:
        data = json.loads(text, object_pairs_hook=_DuplicateCatcher)
    except json.JSONDecodeError as exc:
        return Bundle(fmt=fmt, locale=locale_hint, error=f"JSON 오류: {exc}")
    if not isinstance(data, dict):
        return Bundle(fmt=fmt, locale=locale_hint, error="최상위가 객체가 아닙니다")
    locale = normalize_locale(locale_hint)
    flat, duplicates, non_strings = _flatten(data)
    messages = {key: Message(key=key, source=value if locale in ("en", "") else None,
                             translations={locale: Translation(text=value, present=bool(value.strip()))})
                for key, value in flat.items()}
    notes = [f"문자열이 아닌 값 {len(non_strings)}개"] if non_strings else []
    return Bundle(fmt=fmt, locale=locale, locales=[locale], messages=messages,
                  source_locale=locale if locale in ("en",) else "en",
                  stats={"non_strings": len(non_strings)}, notes=notes,
                  duplicates=duplicates)


def parse_arb(text: str, locale_hint: str = "") -> Bundle:
    try:
        data = json.loads(text, object_pairs_hook=_DuplicateCatcher)
    except json.JSONDecodeError as exc:
        return Bundle(fmt="arb", locale=locale_hint, error=f"JSON 오류: {exc}")
    if not isinstance(data, dict):
        return Bundle(fmt="arb", locale=locale_hint, error="최상위가 객체가 아닙니다")
    locale = normalize_locale(str(data.get("@@locale") or locale_hint))
    messages: dict[str, Message] = {}
    metadata: dict[str, dict] = {}
    for key, value in data.items():
        if key.startswith("@"):
            if key != "@@locale" and isinstance(value, dict):
                metadata[key[1:]] = value
            continue
        if not isinstance(value, str):
            continue
        message = Message(key=key, source=value if locale == "en" else None,
                          translations={locale: Translation(text=value, present=bool(value.strip()))})
        messages[key] = message
    for key, meta in metadata.items():
        if key in messages:
            messages[key].metadata = meta
    return Bundle(fmt="arb", locale=locale, locales=[locale], messages=messages,
                  source_locale="en", stats={"metadata": len(metadata)},
                  notes=[] if "@@locale" in data else ["@@locale 없음"])


# ----------------------------------------------------------------------- strings


def parse_strings(text: str, locale_hint: str = "") -> Bundle:
    messages: dict[str, Message] = {}
    pattern = re.compile(r'"((?:[^"\\]|\\.)*)"\s*=\s*"((?:[^"\\]|\\.)*)"\s*;')
    locale = normalize_locale(locale_hint)
    for match in pattern.finditer(text):
        key = unescape_strings(match.group(1))
        value = unescape_strings(match.group(2))
        messages[key] = Message(key=key, source=value if locale == "en" else None, translations={
            locale: Translation(text=value, present=bool(value.strip()))})
    return Bundle(fmt="strings", locale=locale, locales=[locale], messages=messages,
                  source_locale="en", stats={}, notes=[])


PARSERS = {".po": parse_po, ".xcstrings": parse_xcstrings, ".json": parse_json,
           ".arb": parse_arb, ".strings": parse_strings}


def parse_file(path: Path, locale_hint: str = "") -> tuple[Bundle, object]:
    text, encoding, bom = read_text(path)
    suffix = path.suffix.lower()
    parser = PARSERS.get(suffix)
    if parser is None:
        return Bundle(fmt=suffix, locale=locale_hint, error=f"모르는 형식 {suffix}"), (text, encoding, bom)
    return parser(text, locale_hint), (text, encoding, bom)


def locale_from_name(path: Path) -> str:
    """ko/LC_MESSAGES/django.po · ko.lproj/Localizable.strings · app_ko.arb · git-ko.po → ko."""
    if path.parent.name == "LC_MESSAGES":
        return normalize_locale(path.parent.parent.name)
    if path.suffix == ".strings" and path.parent.suffix == ".lproj":
        return normalize_locale(path.parent.stem)
    stem = path.stem
    stem = re.sub(r"^(app|material|mat|cupertino|messages|message|locale|localizable|django|git|next)"
                  r"[-_]", "", stem, flags=re.I)
    if re.fullmatch(r"[a-z]{2,3}([_-][A-Za-z0-9]{2,8})?", stem):
        return normalize_locale(stem)
    parts = re.split(r"[-_]", stem)
    for candidate in reversed(parts):
        if re.fullmatch(r"[a-z]{2,3}", candidate):
            return normalize_locale(candidate)
    return normalize_locale(stem)
