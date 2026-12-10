"""안전한 고치기 — 빠진 키만 원문으로 채운다. 기존 번역은 건드리지 않는다."""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .audit import audit
from .loader import load_catalog
from .model import Catalog
from .parsers import escape_po, read_text
from .plural import required_categories


@dataclass
class Action:
    kind: str          # add | manual
    locale: str
    key: str
    file: str = ""
    text: str = ""
    rule: str = ""
    detail: str = ""

    def line(self) -> str:
        if self.kind == "add":
            return f"＋ [{self.locale}] {self.key} — {self.file} 에 원문 그대로 추가"
        return f"! [{self.locale}] {self.key} — {self.rule}: {self.detail}"


@dataclass
class ApplyResult:
    out: Path
    added: int = 0
    files: list[str] = field(default_factory=list)
    skipped: int = 0
    score_before: int = 0
    score_after: int = 0
    lost: list[tuple[str, str]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    plan: list[Action] = field(default_factory=list)


def _file_for(catalog: Catalog, locale: str) -> str:
    for info in catalog.files:
        if locale in info.locales and info.fmt != "xcstrings":
            return info.rel
    for info in catalog.files:
        if info.fmt == "xcstrings":
            return info.rel
    return ""


def build_plan(catalog: Catalog, include_manual: bool = True) -> list[Action]:
    result = audit(catalog)
    actions: list[Action] = []
    for finding in result.findings:
        if finding.rule == "missing-key":
            message = catalog.messages.get(finding.key)
            if message is None or message.metadata.get("shouldTranslate") is False:
                continue
            source_value = message.source
            if source_value is None and message.origin == "po":
                source_value = message.key
            if not (source_value or "").strip():
                continue  # 원문이 없으면 키 이름을 번역문에 넣지 않는다 — 손으로 정할 일
            actions.append(Action("add", finding.locale, message.key,
                                  file=_file_for(catalog, finding.locale),
                                  text=source_value))
        elif include_manual and finding.severity in ("block", "warn") and finding.rule != "missing-key":
            actions.append(Action("manual", finding.locale, finding.key, rule=finding.rule,
                                  detail=finding.detail))
    return actions


def _insert_into_json(path: Path, items: list[tuple[str, str]]) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("최상위가 객체가 아닙니다")
    for key, value in items:
        if key in data:
            continue
        data[key] = value
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _append_po(path: Path, entries: list[dict]) -> None:
    text = read_text(path)[0]
    if text and not text.endswith("\n"):
        text += "\n"
    blocks = []
    for entry in entries:
        lines = []
        if entry.get("context"):
            lines.append(f'msgctxt "{escape_po(entry["context"])}"')
        lines.append(f'msgid "{escape_po(entry["msgid"])}"')
        if entry.get("plural"):
            lines.append(f'msgid_plural "{escape_po(entry["plural"])}"')
            count = max(1, entry.get("forms") or 1)
            lines.extend(f'msgstr[{index}] ""' for index in range(count))
        else:
            lines.append('msgstr ""')
        blocks.append("\n".join(lines) + "\n")
    path.write_text(text + ("\n" if blocks else "") + "\n".join(blocks), encoding="utf-8")


def _add_to_xcstrings(path: Path, items: list[dict]) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    strings = data.setdefault("strings", {})
    for item in items:
        key = item["key"]
        entry = strings.setdefault(key, {})
        localizations = entry.setdefault("localizations", {})
        if item["locale"] in localizations:
            continue
        if item.get("branches"):
            plural = {category: {"stringUnit": {"state": "new", "value": value}}
                      for category, value in item["branches"].items()}
            localizations[item["locale"]] = {"variations": {"plural": plural}}
        else:
            localizations[item["locale"]] = {"stringUnit": {"state": "new",
                                                            "value": item["value"]}}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _append_strings(path: Path, items: list[tuple[str, str]]) -> None:
    text = read_text(path)[0]
    if text and not text.endswith("\n"):
        text += "\n"
    lines = [f'"{key.replace(chr(34), chr(92) + chr(34))}" = '
             f'"{value.replace(chr(34), chr(92) + chr(34))}";' for key, value in items]
    path.write_text(text + "\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def apply_plan(catalog: Catalog, out_dir: str | Path) -> ApplyResult:
    out = Path(out_dir).expanduser().resolve()
    if out == catalog.root or catalog.root in out.parents:
        raise ValueError("출력 폴더가 원본 안입니다 — 원본을 덮어쓰지 않습니다")
    before = audit(catalog)
    plan = build_plan(catalog)
    additions = [action for action in plan if action.kind == "add"]

    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(catalog.root, out)
    result = ApplyResult(out=out, plan=plan, score_before=before.score)

    grouped: dict[str, list[Action]] = {}
    for action in additions:
        if not action.file:
            result.skipped += 1
            continue
        grouped.setdefault(action.file, []).append(action)

    for rel, actions in grouped.items():
        path = out / rel
        if not path.exists():
            result.errors.append(f"{rel}: 사본에 없음")
            continue
        try:
            if path.suffix == ".po":
                entries = []
                for action in actions:
                    message = catalog.messages[action.key]
                    forms = required_categories(action.locale)
                    if message.source_plural:
                        entries.append({"msgid": message.source or message.key,
                                        "context": message.context,
                                        "plural": message.source_plural,
                                        "forms": len(forms) if forms else 2})
                    else:
                        entries.append({"msgid": message.source or message.key,
                                        "context": message.context})
                _append_po(path, entries)
            elif path.suffix == ".xcstrings":
                items = []
                for action in actions:
                    message = catalog.messages[action.key]
                    items.append({"key": action.key, "locale": action.locale,
                                  "value": message.source or message.key,
                                  "branches": message.metadata.get("source_branches")})
                _add_to_xcstrings(path, items)
            elif path.suffix in (".json", ".arb"):
                items = [(action.key, catalog.messages[action.key].source or action.key)
                         for action in actions]
                _insert_into_json(path, items)
            elif path.suffix == ".strings":
                items = [(action.key, catalog.messages[action.key].source or action.key)
                         for action in actions]
                _append_strings(path, items)
            else:
                result.skipped += len(actions)
                continue
            result.files.append(rel)
            result.added += len(actions)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            result.errors.append(f"{rel}: {exc}")

    after_catalog = load_catalog(out, source=catalog.source_locale)
    after_catalog.glossary = catalog.glossary
    after_catalog.budgets = catalog.budgets
    after = audit(after_catalog, glossary=catalog.glossary, budgets=catalog.budgets)
    result.score_after = after.score
    for key, message in catalog.messages.items():
        for locale, translation in message.translations.items():
            if not translation.present:
                continue
            found = after_catalog.messages.get(key)
            now = found.get(locale) if found else None
            if now is None or not now.present \
                    or now.merged_text() != translation.merged_text():
                result.lost.append((key, locale))
    return result
