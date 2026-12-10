"""폴더 하나를 카탈로그로 — 파일을 찾고, 읽고, 키 하나로 합친다."""

from __future__ import annotations

import json
from pathlib import Path

from .model import Catalog, FileInfo, Message, Translation
from .parsers import parse_file, locale_from_name, read_text
from .plural import normalize_locale

SUFFIXES = (".po", ".xcstrings", ".json", ".arb", ".strings")
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "build", "dist",
             ".dart_tool", ".next", "work", ".pytest_cache", "Pods", "DerivedData"}
MAX_BYTES = 8 * 1024 * 1024


def find_files(root: Path) -> list[Path]:
    if root.is_file():
        return [root]
    found: list[Path] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in SUFFIXES:
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(root).parts[:-1]):
            continue
        found.append(path)
    return found


def load_catalog(root: str | Path, source: str = "", glossary: str = "",
                 budgets: str = "") -> Catalog:
    base = Path(root).expanduser().resolve()
    if not base.exists():
        raise FileNotFoundError(str(base))
    catalog = Catalog(root=base if base.is_dir() else base.parent)
    bundles = []
    for path in find_files(base):
        rel = str(path.relative_to(catalog.root)) if base.is_dir() else path.name
        size = path.stat().st_size
        if size > MAX_BYTES:
            catalog.notes.append(f"{rel}: {size:,}바이트 — 너무 커서 건너뜀")
            continue
        hint = locale_from_name(path)
        bundle, (text, encoding, bom) = parse_file(path, hint)
        info = FileInfo(rel=rel, fmt=bundle.fmt, locales=list(bundle.locales), size=size,
                        encoding=encoding, bom=bom, crlf="\r\n" in text,
                        error=bundle.error, messages=len(bundle.messages), extra=dict(bundle.stats))
        catalog.files.append(info)
        if bundle.error:
            catalog.notes.append(f"{rel}: {bundle.error}")
            continue
        bundles.append(bundle)
        catalog.notes.extend(f"{rel}: {note}" for note in bundle.notes)

    source_locale = normalize_locale(source) if source else ""
    if not source_locale:
        for bundle in bundles:
            if bundle.fmt == "xcstrings" and bundle.source_locale:
                source_locale = bundle.source_locale
                break
    if not source_locale:
        all_locales = {loc for bundle in bundles for loc in bundle.locales}
        source_locale = "en" if "en" in all_locales else "en"

    catalog.source_locale = source_locale
    catalog.source_from_msgid = bool(bundles) and all(b.fmt == "po" for b in bundles)

    for bundle in bundles:
        catalog.formats.append(bundle.fmt)
        for locale in bundle.locales:
            if locale and locale not in catalog.locales:
                catalog.locales.append(locale)
        for key, parsed in bundle.messages.items():
            message = catalog.messages.get(key)
            if message is None:
                message = Message(key=parsed.key, source=parsed.source, source_plural=parsed.source_plural,
                                  context=parsed.context, origin=bundle.fmt, metadata=dict(parsed.metadata))
                catalog.messages[key] = message
            else:
                if parsed.source is not None and (message.source in (None, message.key)
                                                  or bundle.locale == source_locale):
                    message.source = parsed.source
                if parsed.source_plural and not message.source_plural:
                    message.source_plural = parsed.source_plural
                message.metadata.update(parsed.metadata or {})
            for locale, translation in parsed.translations.items():
                if translation is None:
                    continue
                if locale in message.translations and message.translations[locale].present \
                        and translation.present:
                    catalog.duplicates.append((key, locale))
                    catalog.notes.append(f"중복 키: {key} [{locale}] — {bundle.fmt} 파일이 두 번 정의")
                message.translations[locale] = translation

    if not catalog.messages:
        catalog.notes.append("메시지를 하나도 읽지 못했습니다")
    if source_locale and source_locale not in catalog.locales:
        catalog.notes.append(f"소스 언어 {source_locale} 파일이 없습니다 — 원문은 msgid/키를 씁니다")
    catalog.locales.sort()

    if glossary:
        catalog.glossary = load_glossary(glossary)
    if budgets:
        catalog.budgets = load_budgets(budgets)
    return catalog


def load_glossary(path: str | Path) -> dict:
    data = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    if isinstance(data, list):
        data = {"terms": data}
    if not isinstance(data, dict) or not isinstance(data.get("terms"), list):
        raise ValueError("용어집은 {\"terms\": [...]} 모양이어야 합니다")
    for term in data["terms"]:
        if not isinstance(term, dict) or not term.get("term"):
            raise ValueError("용어집 항목에 term 이 없습니다")
        if term.get("severity", "warn") not in ("block", "warn", "info"):
            raise ValueError(f"용어집 severity 가 이상합니다: {term.get('severity')}")
    return data


def load_budgets(path: str | Path) -> dict:
    data = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("예산은 {\"default\": 40, \"keys\": {...}} 모양이어야 합니다")
    return data


def catalog_from_texts(files: dict[str, str], source: str = "en", glossary: dict | None = None,
                       budgets: dict | None = None, root: str | Path | None = None) -> Catalog:
    """테스트·데모용 — {상대경로: 내용} 으로 바로 카탈로그를 만든다."""
    import tempfile

    base = Path(tempfile.mkdtemp(prefix="i18n-guard-")) if root is None else Path(root)
    for rel, text in files.items():
        path = base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_text(text, encoding="utf-8")
    catalog = load_catalog(base, source=source)
    catalog.glossary = glossary
    catalog.budgets = budgets
    return catalog
