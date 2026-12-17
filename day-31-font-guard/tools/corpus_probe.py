#!/usr/bin/env python3
"""공개 코퍼스 실측 — Google Fonts 에서 **실제 폰트 파일**과 **실제 글**을 받아 잰다.

    python3 tools/corpus_probe.py                # 내려받아 재고 work/corpus-report.json
    python3 tools/corpus_probe.py --limit 4      # 가족 수 제한(빠르게)

내려받은 폰트·글은 `/workspace/.tmp-d31/` 에만 두고 **저장소에 넣지 않는다**.
라이선스가 있는 바이너리를 공개 저장소에 재배포하지 않기 위해서다.

재는 것:
  1. 폰트 파일 자체 — 용기·크기·UPM·무게·글리프·`fsType`·라이선스 문장
  2. 실제 글 두 벌(한국어 위키백과·영문 위키백과)과 이 시리즈가 공개한 캡션 30편에 대한 **덮음**
  3. Google Fonts 가 나눠 보내는 **subset 의 unicode-range 청구** — 그 범위의 글자가 정말 그 파일에 있나
"""

from __future__ import annotations

import argparse
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

from font_guard import css as css_mod
from font_guard import text as text_mod
from font_guard.face import Face

CACHE = Path("/workspace/.tmp-d31")
FONT_CACHE = CACHE / "fonts"
TEXT_CACHE = CACHE / "text"
OUT = Path(__file__).resolve().parent.parent / "work"

UA_MODERN = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
             "Chrome/124.0 Safari/537.36")
UA_LEGACY = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_6_8) AppleWebKit/534.59.10 "
             "(KHTML, like Gecko) Version/5.1.9 Safari/534.59.10")

FAMILIES = [
    ("Nanum Gothic", "Nanum+Gothic:wght@400;700", "ko"),
    ("Noto Sans KR", "Noto+Sans+KR:wght@400", "ko"),
    ("Do Hyeon", "Do+Hyeon", "ko"),
    ("Jua", "Jua", "ko"),
    ("Black Han Sans", "Black+Han+Sans", "ko"),
    ("Gowun Dodum", "Gowun+Dodum", "ko"),
    ("Inter", "Inter:wght@400", "latin"),
    ("Roboto", "Roboto:wght@400", "latin"),
    ("Lato", "Lato:wght@400", "latin"),
    ("Montserrat", "Montserrat:wght@400", "latin"),
    ("Source Code Pro", "Source+Code+Pro:wght@400", "latin"),
    ("Bebas Neue", "Bebas+Neue", "latin"),
    ("Playfair Display", "Playfair+Display:wght@400", "latin"),
    ("Space Grotesk", "Space+Grotesk:wght@400", "latin"),
]

SUBSET_FAMILIES = [("Nanum Gothic", "Nanum+Gothic:wght@400"), ("Gowun Dodum", "Gowun+Dodum")]


def fetch(url: str, target: Path, timeout: int = 60) -> bytes:
    if target.exists():
        return target.read_bytes()
    request = urllib.request.Request(url, headers={"User-Agent": UA_LEGACY})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = response.read()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(body)
    return body


def fetch_text(url: str, target: Path) -> bytes:
    if target.exists():
        return target.read_bytes()
    request = urllib.request.Request(url, headers={"User-Agent": "font-guard/0.1 (probe)"})
    with urllib.request.urlopen(request, timeout=60) as response:
        body = response.read()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(body)
    return body


def css_for(spec: str, ua: str) -> str:
    url = f"https://fonts.googleapis.com/css2?family={spec}&display=swap"
    request = urllib.request.Request(url, headers={"User-Agent": ua})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read().decode("utf-8")


def wikipedia(title: str, lang: str = "ko") -> str:
    slug = urllib.parse.quote(title)
    url = (f"https://{lang}.wikipedia.org/w/api.php?action=query&prop=extracts&explaintext=1"
           f"&format=json&formatversion=2&titles={slug}")
    body = json.loads(fetch_text(url, TEXT_CACHE / f"wiki-{lang}-{slug}.json"))
    pages = body.get("query", {}).get("pages", [])
    if not pages:
        return ""
    return pages[0].get("extract", "")


def captions_text() -> str:
    root = Path(__file__).resolve().parent.parent.parent
    parts = []
    for folder in sorted(root.glob("day-*/instagram-caption.md")):
        parts.append(folder.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(parts)


def download_ttf(family: str, spec: str) -> list[dict]:
    """레거시 UA 로 받으면 Google 이 **한 파일 TTF** 로 준다(부분집합 아님)."""
    css_text = css_for(spec, UA_LEGACY)
    sheet = css_mod.parse_css(css_text)
    out = []
    for index, rule in enumerate(sheet.faces):
        if not rule.urls:
            continue
        url = rule.urls[0]
        suffix = next((ext for ext in (".ttf", ".woff2", ".woff", ".otf") if ext in url), ".bin")
        name = f"{family.replace(' ', '')}-{rule.weight[0] if rule.weight else 400}{suffix}"
        path = FONT_CACHE / name
        try:
            data = fetch(url, path)
        except Exception as exc:  # 네트워크 실패는 기록하고 계속
            out.append({"family": family, "error": str(exc), "url": url})
            continue
        out.append({"family": family, "path": str(path), "bytes": len(data),
                    "css_weight": rule.weight, "url": url})
    return out


def measure_font(row: dict, texts: dict[str, text_mod.TextProfile]) -> dict:
    start = time.perf_counter()
    face = Face.load(row["path"])
    parse_ms = (time.perf_counter() - start) * 1000
    record = {
        "family": row["family"], "file": Path(row["path"]).name, "bytes": row["bytes"],
        "format": face.format, "flavor": face.flavor, "parse_ms": round(parse_ms, 1),
        "upm": face.upm, "weight_class": face.weight_class, "family_name": face.family,
        "is_variable": face.is_variable, "axes": sorted(face.axes),
        "glyphs": face.maxp.num_glyphs if face.maxp else None,
        "mapped": len(face.cmap.mapping) if face.cmap else None,
        "cmap": face.cmap.label if face.cmap else None,
        "fs_type": face.fs_type,
        "space": face.space.available if face.space else False,
        "empty_glyphs": len(face.space.empty) if face.space and face.space.available else None,
        "has_license": bool(face.names.get(13)) if face.names else False,
        "has_license_url": bool(face.names.get(14)) if face.names else False,
        "has_copyright": bool(face.names.get(0)) if face.names else False,
        "hangul_ratio": None, "cover": {},
    }
    if face.cmap:
        record["hangul_ratio"] = round(
            sum(1 for code in range(0xAC00, 0xD7A4) if face.covers(code)) / 11172, 4)
    for name, profile in texts.items():
        missing = [code for code in sorted(profile.codepoints) if not face.covers(code)]
        by_class: dict[str, int] = {}
        for code in missing:
            kind = text_mod.classify(code)
            by_class[kind] = by_class.get(kind, 0) + 1
        record["cover"][name] = {
            "chars": profile.unique,
            "covered": profile.unique - len(missing),
            "ratio": round(1 - len(missing) / max(1, profile.unique), 4),
            "missing": len(missing),
            "missing_classes": dict(sorted(by_class.items(), key=lambda item: -item[1])),
            "missing_sample": text_mod.sample(missing, 6),
        }
    return record


def subset_claims(family: str, spec: str, limit: int) -> dict:
    """Google 이 나눠 보낸 subset 의 unicode-range 가 사실인지 확인한다."""
    css_text = css_for(spec, UA_MODERN)
    sheet = css_mod.parse_css(css_text)
    faces = [rule for rule in sheet.faces if rule.unicode_ranges and rule.urls]
    rows = []
    checked = 0
    outside = 0
    mismatched = 0
    declared_total = 0
    for index, rule in enumerate(faces[:limit]):
        url = rule.urls[0]
        target = FONT_CACHE / f"{family.replace(' ', '')}-subset-{index:03d}.woff2"
        try:
            fetch(url, target)
            face = Face.load(target)
        except Exception:
            continue
        checked += 1
        declared = sum(end - start + 1 for start, end in rule.unicode_ranges)
        declared_total += declared
        absent = []
        for start, end in rule.unicode_ranges:
            for code in range(start, end + 1):
                if not face.covers(code):
                    absent.append(code)
        present_outside = [code for code in face.cmap.mapping
                           if not rule.covers_codepoint(code)] if face.cmap else []
        if absent:
            mismatched += 1
        outside += len(present_outside)
        rows.append({"file": target.name, "declared": declared, "absent": len(absent),
                     "absent_sample": text_mod.sample(absent, 5),
                     "present_outside": len(present_outside),
                     "bytes": target.stat().st_size})
    return {
        "family": family,
        "faces_in_css": len(sheet.faces),
        "checked": checked,
        "declared_codepoints": declared_total,
        "faces_with_absent": mismatched,
        "present_outside_total": outside,
        "rows": rows,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=len(FAMILIES))
    parser.add_argument("--subsets", type=int, default=40)
    args = parser.parse_args(argv)
    FONT_CACHE.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(exist_ok=True)

    korean = wikipedia("한글")
    typography = wikipedia("Typography", "en")
    captions = captions_text()
    texts = {
        "korean_wiki": text_mod.profile_text(korean),
        "english_wiki": text_mod.profile_text(typography),
        "captions": text_mod.profile_text(captions),
    }
    (CACHE / "texts.json").write_text(json.dumps(
        {name: {"chars": profile.unique, "total": profile.total_chars}
         for name, profile in texts.items()}, ensure_ascii=False, indent=2), encoding="utf-8")

    rows, errors = [], []
    for family, spec, _kind in FAMILIES[:args.limit]:
        for row in download_ttf(family, spec):
            if "error" in row:
                errors.append(row)
                continue
            try:
                rows.append(measure_font(row, texts))
            except Exception as exc:
                errors.append({"family": family, "error": str(exc), "path": row["path"]})

    claims = []
    for family, spec in SUBSET_FAMILIES:
        try:
            claims.append(subset_claims(family, spec, args.subsets))
        except Exception as exc:
            errors.append({"family": family, "error": f"subset: {exc}"})

    summary = {
        "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "fonts": len(rows),
        "families": len({row["family"] for row in rows}),
        "bytes_total": sum(row["bytes"] for row in rows),
        "formats": sorted({row["format"] for row in rows}),
        "fs_type_values": sorted({row["fs_type"] for row in rows}),
        "upms": sorted({row["upm"] for row in rows if row["upm"]}),
        "weights": sorted({row["weight_class"] for row in rows if row["weight_class"]}),
        "license_missing": sum(1 for row in rows if not row["has_license"]),
        "license_url_missing": sum(1 for row in rows if not row["has_license_url"]),
        "copyright_missing": sum(1 for row in rows if not row["has_copyright"]),
        "glyph_checkable": sum(1 for row in rows if row["space"]),
        "empty_glyphs_total": sum(row["empty_glyphs"] or 0 for row in rows),
        "hangul_full": sum(1 for row in rows if (row["hangul_ratio"] or 0) > 0.999),
        "hangul_none": sum(1 for row in rows if (row["hangul_ratio"] or 0) == 0),
        "parse_ms_median": sorted(row["parse_ms"] for row in rows)[len(rows) // 2] if rows else None,
        "texts": {name: {"chars": profile.unique, "total": profile.total_chars}
                  for name, profile in texts.items()},
    }
    report = {"summary": summary, "rows": rows, "errors": errors, "subset_claims": claims}
    (OUT / "corpus-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"폰트 {summary['fonts']}개 · 가족 {summary['families']} · "
          f"{summary['bytes_total'] / 1024 / 1024:.1f}MB · 형식 {summary['formats']}")
    print(f"fsType {summary['fs_type_values']} · UPM {summary['upms']} · "
          f"무게 {summary['weights']}")
    print(f"라이선스 문장 없음 {summary['license_missing']} · URL 없음 "
          f"{summary['license_url_missing']} · 저작권 없음 {summary['copyright_missing']}")
    print(f"한글 전체 덮음 {summary['hangul_full']} · 한글 0 {summary['hangul_none']} · "
          f"파싱 중앙값 {summary['parse_ms_median']}ms")
    for name, profile in texts.items():
        print(f"  글 {name}: {profile.unique}자 (전체 {profile.total_chars}자)")
    for claim in claims:
        print(f"subset {claim['family']}: CSS face {claim['faces_in_css']} · 검사 "
              f"{claim['checked']} · 청구 글자 {claim['declared_codepoints']:,} · "
              f"빠진 글자 있는 파일 {claim['faces_with_absent']} · 범위 밖 글자 "
              f"{claim['present_outside_total']}")
    if errors:
        print(f"실패 {len(errors)}건")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
