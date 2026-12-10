#!/usr/bin/env python3
"""실측 — 공개 번역 코퍼스로 재고, polib·Babel 과 대조한다.

    python3 tools/measure.py            # 내려받아 재고 work/measure-report.json 에 쓴다

코퍼스는 저장소에 넣지 않는다( /workspace/tmp/day24-corpus ). 측정에 쓴 원본 파일과
라이선스는 README 에 적는다. polib·babel 은 선택 의존성(measure extra).
"""

from __future__ import annotations

import json
import sys
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = Path("/workspace/tmp/day24-corpus")
OUT = ROOT / "work" / "measure-report.json"

GIT = {lang: f"https://raw.githubusercontent.com/git/git/HEAD/po/{lang}.po"
       for lang in ("de", "ko", "pl", "zh_CN")}
DJANGO = {lang: ("https://raw.githubusercontent.com/django/django/HEAD/django/conf/locale/"
                 f"{lang}/LC_MESSAGES/django.po")
          for lang in ("ko", "ja", "de", "pl", "ar", "fr", "es", "ru", "zh_Hans")}
XCSTRINGS = {
    "twine": ("msasikanth/twine", "iosApp/Localizable.xcstrings"),
    "applite": ("milanvarady/Applite", "Localizable.xcstrings"),
    "neardrop": ("grishka/NearDrop", "NearDrop/Localizable.xcstrings"),
    "nudge": ("macadmins/nudge", "Localizable.xcstrings"),
    "quicklook": ("Marginal/QuickLookVideo", "app/Localizable.xcstrings"),
    "winston": ("lo-cafe/winston", "Localizable.xcstrings"),
}
NEXT_INTL = {lang: ("https://raw.githubusercontent.com/amannn/next-intl/HEAD/examples/"
                    f"example-app-router/messages/{lang}.json") for lang in ("en", "de")}
FLUTTER = {lang: ("https://raw.githubusercontent.com/flutter/flutter/HEAD/packages/"
                  f"flutter_localizations/lib/src/l10n/material_{lang}.arb")
           for lang in ("en", "ko", "ar", "pl", "ru", "de", "ja", "zh")}
LIBRESCORE = {lang: (f"https://raw.githubusercontent.com/LibreScore/app-librescore/HEAD/l10n/"
                     f"app_{lang}.arb") for lang in ("en", "ko", "ar", "pl")}


def fetch(url: str, path: Path) -> Path:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(url, timeout=60) as response:
            path.write_bytes(response.read())
    return path


def build_corpus() -> dict[str, Path]:
    dirs: dict[str, Path] = {}
    dirs["git-po"] = CACHE / "git-po"
    for lang, url in GIT.items():
        fetch(url, dirs["git-po"] / f"{lang}.po")
    dirs["django-po"] = CACHE / "django-po"
    for lang, url in DJANGO.items():
        fetch(url, dirs["django-po"] / f"{lang}.po")
    for name, (repo, rel) in XCSTRINGS.items():
        target = CACHE / f"xc-{name}" / Path(rel).name
        fetch(f"https://raw.githubusercontent.com/{repo}/HEAD/{rel}", target)
        dirs[f"xc-{name}"] = target.parent
    dirs["next-messages"] = CACHE / "next-messages"
    for lang, url in NEXT_INTL.items():
        fetch(url, dirs["next-messages"] / f"{lang}.json")
    dirs["flutter-arb"] = CACHE / "flutter-arb"
    for lang, url in FLUTTER.items():
        fetch(url, dirs["flutter-arb"] / f"material_{lang}.arb")
    dirs["librescore-arb"] = CACHE / "librescore-arb"
    for lang, url in LIBRESCORE.items():
        fetch(url, dirs["librescore-arb"] / f"app_{lang}.arb")
    return dirs


def po_crosscheck(directory: Path) -> dict:
    import polib

    from i18n_guard.parsers import locale_from_name, parse_po

    files = mismatches = entries = 0
    text_pairs = text_mismatch = plural_pairs = plural_mismatch = 0
    details = []
    for path in sorted(directory.glob("*.po")):
        files += 1
        ours = parse_po(path.read_text(encoding="utf-8"), locale_from_name(path))
        theirs = polib.pofile(str(path))
        entries += len(theirs)
        expected = len(theirs) - len(theirs.obsolete_entries())
        if len(ours.messages) != expected:
            mismatches += 1
            details.append({"file": path.name, "ours": len(ours.messages), "polib": expected})
            continue
        for entry in theirs:
            if entry.obsolete:
                continue
            key = entry.msgid if not entry.msgctxt else f"{entry.msgctxt}\u0004{entry.msgid}"
            found = ours.messages.get(key)
            if found is None:
                mismatches += 1
                continue
            translation = found.translations.get(ours.locale)
            if translation is None:
                mismatches += 1
                continue
            if entry.msgid_plural:
                plural_pairs += 1
                if translation.plural != {str(k): v for k, v in entry.msgstr_plural.items()}:
                    plural_mismatch += 1
            else:
                text_pairs += 1
                if (translation.text or "") != entry.msgstr:
                    text_mismatch += 1
    return {"files": files, "entries": entries, "file_count_mismatch": mismatches,
            "text_pairs": text_pairs, "text_mismatch": text_mismatch,
            "plural_pairs": plural_pairs, "plural_mismatch": plural_mismatch,
            "details": details[:5]}


def babel_crosscheck() -> dict:
    from babel.core import Locale

    from i18n_guard import plural

    checked = 0
    mismatch = []
    for language, categories in plural.table()["languages"].items():
        try:
            computed = [c for c in plural.ORDER
                        if c in {Locale.parse(language).plural_form(n) for n in range(1000)}]
        except Exception:
            continue
        checked += 1
        if computed != categories:
            mismatch.append({"language": language, "ours": categories, "babel": computed})
    return {"checked": checked, "mismatch": len(mismatch), "details": mismatch[:5]}


def audit_corpus(directory: Path) -> dict:
    from i18n_guard.audit import audit
    from i18n_guard.loader import load_catalog

    catalog = load_catalog(directory)
    result = audit(catalog)
    per_locale = {locale: stats for locale, stats in result.stats["locales"].items()}
    return {
        "root": str(directory), "messages": len(catalog.messages), "locales": catalog.locales,
        "files": [{"rel": info.rel, "fmt": info.fmt, "locales": info.locales,
                   "encoding": info.encoding, "bom": info.bom, "crlf": info.crlf,
                   "messages": info.messages} for info in catalog.files],
        "score": result.score, "verdict": result.verdict,
        "counts": result.counts(), "top_rules": dict(list(result.rules_hit().items())[:10]),
        "per_locale": per_locale,
        "notes": catalog.notes[:5],
    }


def evidence(directory: Path, rules: list[str], limit: int = 3) -> list[dict]:
    from i18n_guard.audit import audit, source_text
    from i18n_guard.loader import load_catalog

    catalog = load_catalog(directory)
    result = audit(catalog)
    out = []
    for rule in rules:
        for finding in [f for f in result.findings if f.rule == rule][:limit]:
            message = catalog.messages.get(finding.key)
            translation = message.get(finding.locale) if message else None
            out.append({"rule": rule, "locale": finding.locale, "key": finding.key,
                        "detail": finding.detail,
                        "source": source_text(message)[:160] if message else "",
                        "target": (translation.merged_text()[:160] if translation else "")})
    return out


def main() -> int:
    sys.path.insert(0, str(ROOT))
    dirs = build_corpus()

    report: dict = {"corpora": {}, "po_crosscheck": {}, "babel": babel_crosscheck()}
    for name, directory in dirs.items():
        report["corpora"][name] = audit_corpus(directory)

    report["po_crosscheck"] = {
        "git": po_crosscheck(dirs["git-po"]),
        "django": po_crosscheck(dirs["django-po"]),
    }

    report["evidence"] = {
        "git_placeholders": evidence(dirs["git-po"], ["placeholder-count", "placeholder-type"]),
        "git_plural": evidence(dirs["git-po"], ["plural-forms-short", "plural-extra-category"]),
        "twine_state": evidence(dirs["xc-twine"], ["state-new"], limit=4),
        "applite_state": evidence(dirs["xc-applite"], ["state-new"], limit=3),
        "flutter_missing": evidence(dirs["flutter-arb"], ["missing-key"], limit=3),
        "librescore_missing": evidence(dirs["librescore-arb"], ["missing-key"], limit=3),
        "next_identical": evidence(dirs["next-messages"], ["untranslated-identical"], limit=2),
    }

    from i18n_guard.audit import audit, compare
    from i18n_guard.fix import apply_plan
    from i18n_guard.loader import load_catalog

    broken = load_catalog(ROOT / "examples" / "broken",
                          glossary=str(ROOT / "examples" / "glossary.json"),
                          budgets=str(ROOT / "examples" / "budgets.json"))
    fixed = load_catalog(ROOT / "examples" / "fixed",
                         glossary=str(ROOT / "examples" / "glossary.json"),
                         budgets=str(ROOT / "examples" / "budgets.json"))
    broken_audit, fixed_audit = audit(broken), audit(fixed)
    result = apply_plan(broken, ROOT / "work" / "applied")
    applied_catalog = load_catalog(ROOT / "work" / "applied",
                                   glossary=str(ROOT / "examples" / "glossary.json"),
                                   budgets=str(ROOT / "examples" / "budgets.json"))
    difference = compare(broken_audit, audit(applied_catalog))
    report["example"] = {
        "before": {"score": broken_audit.score, "verdict": broken_audit.verdict,
                   "counts": broken_audit.counts()},
        "after": {"score": fixed_audit.score, "verdict": fixed_audit.verdict,
                  "counts": fixed_audit.counts()},
        "apply": {"added": result.added, "files": result.files, "lost": len(result.lost),
                  "score": [result.score_before, result.score_after],
                  "resolved": {f"{rule}[{locale}]": count
                               for (rule, locale), count in difference["resolved"].items()},
                  "appeared": {f"{rule}[{locale}]": count
                               for (rule, locale), count in difference["appeared"].items()}},
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"{OUT} — {OUT.stat().st_size:,}바이트")
    for name, data in report["corpora"].items():
        print(f"  {name:<16} messages {data['messages']:>7,} · locales {len(data['locales']):>2} "
              f"· {data['score']:>3}/100 {data['verdict']} · {data['counts']}")
    print("polib:", report["po_crosscheck"])
    print("babel:", report["babel"])
    print("example:", report["example"]["before"], "→", report["example"]["after"],
          "apply", report["example"]["apply"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
