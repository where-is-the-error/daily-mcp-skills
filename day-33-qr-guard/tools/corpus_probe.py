#!/usr/bin/env python3
"""공개 QR 사진 코퍼스 실측 — zxing blackbox (Apache-2.0) 180장.

    python3 tools/corpus_probe.py [--dir work/corpus] [--fetch] [--out work/corpus-report.json]

코퍼스는 저장소에 넣지 않는다(`work/` 는 .gitignore). --fetch 는 zxing/zxing 의
core/src/test/resources/blackbox/(multi-)?qrcode-N/ 에서 이미지와 기대 텍스트(.txt)를 받는다.
각 사진에 대해 이 패키지의 격자 리더(자체 디코더·Reed–Solomon 포함)와 OpenCV·zxing-cpp
디코더를 모두 돌려, 기대 텍스트와의 일치·서로의 일치·기하 판독률·명암 분포를 센다.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import statistics
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from qr_guard import reader  # noqa: E402

TREE_URL = "https://api.github.com/repos/zxing/zxing/git/trees/master?recursive=1"
RAW = "https://raw.githubusercontent.com/zxing/zxing/master/"
PREFIX = "core/src/test/resources/blackbox/"
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif")


def fetch_corpus(dest: Path) -> int:
    req = urllib.request.Request(TREE_URL, headers={"User-Agent": "qr-guard-corpus"})
    tree = json.loads(urllib.request.urlopen(req, timeout=60).read())["tree"]
    wanted = [item["path"] for item in tree
              if item["path"].startswith(PREFIX + "qrcode-") or item["path"].startswith(PREFIX + "multi-qrcode-")]
    wanted = [p for p in wanted if p.lower().endswith(IMAGE_SUFFIXES + (".txt",))]
    def get(path: str) -> None:
        target = dest / path
        if target.exists() and target.stat().st_size:
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        req2 = urllib.request.Request(RAW + path, headers={"User-Agent": "qr-guard-corpus"})
        target.write_bytes(urllib.request.urlopen(req2, timeout=90).read())
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        list(pool.map(get, wanted))
    return len(wanted)


def _expected(path: Path) -> str | None:
    txt = path.with_suffix(".txt")
    if not txt.exists():
        return None
    return txt.read_text(encoding="utf-8")


def _norm(text: str | None) -> str | None:
    if text is None:
        return None
    return text.replace("\r\n", "\n").rstrip("\n")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", default=str(ROOT / "work" / "corpus"))
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--out", default=str(ROOT / "work" / "corpus-report.json"))
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()
    dest = Path(args.dir)
    if args.fetch:
        print("받는 중…", fetch_corpus(dest))
    files = sorted(p for p in dest.rglob("*") if p.suffix.lower() in IMAGE_SUFFIXES)
    if args.limit:
        files = files[: args.limit]
    if not files:
        print("이미지가 없습니다 — --fetch 또는 --dir 를 확인하세요", file=sys.stderr)
        return 1

    rows = []
    t0 = time.time()
    for path in files:
        started = time.time()
        rec: dict = {"file": str(path.relative_to(dest)), "set": path.parent.name}
        try:
            result = reader.read_image(path)
        except Exception as exc:  # noqa: BLE001
            rec["error"] = str(exc)
            rows.append(rec)
            continue
        expected = _expected(path)
        g = result.geometry
        d = result.decode
        c = result.contrast
        exp = _norm(expected)
        rec.update({
            "expected": expected is not None,
            "found": g.found, "method": g.method, "version": g.version,
            "module_px": None if g.module_px is None else round(g.module_px, 2),
            "own_ok": d.own_ok, "own_text": d.text, "own_corrected": d.corrected,
            "opencv_text": d.opencv_text, "zxing_text": d.zxing_text,
            "own_match_expected": (exp is not None and _norm(d.text) == exp) if d.own_ok else False,
            "opencv_match_expected": (exp is not None and _norm(d.opencv_text) == exp) if d.opencv_text else False,
            "zxing_match_expected": (exp is not None and _norm(d.zxing_text) == exp) if d.zxing_text else False,
            "own_eq_zxing": (d.text == d.zxing_text) if (d.own_ok and d.zxing_text is not None) else None,
            "own_eq_opencv": (d.text == d.opencv_text) if (d.own_ok and d.opencv_text is not None) else None,
            "contrast": None if c is None else c.ratio,
            "inverted": None if c is None else c.inverted,
            "ms": round((time.time() - started) * 1000, 1),
        })
        rows.append(rec)
    elapsed = time.time() - t0

    expected_rows = [r for r in rows if r.get("expected")]
    found = [r for r in rows if r.get("found")]
    own_ok = [r for r in rows if r.get("own_ok")]
    both = [r for r in rows if r.get("own_eq_zxing") is not None]
    both_cv = [r for r in rows if r.get("own_eq_opencv") is not None]
    contrasts = [r["contrast"] for r in found if r.get("contrast") is not None]
    modules = [r["module_px"] for r in found if r.get("module_px") is not None]
    versions = [r["version"] for r in found if r.get("version") is not None]
    report = {
        "corpus": "zxing/zxing blackbox qrcode-1..6 + multi-qrcode-1 (Apache-2.0), photos in the wild",
        "images": len(rows), "with_expected_text": len(expected_rows),
        "geometry_found": len(found), "geometry_methods": {m: sum(1 for r in found if r.get("method") == m)
                                                           for m in sorted({r.get("method") for r in found})},
        "own_decoded": len(own_ok),
        "own_match_expected": sum(1 for r in expected_rows if r.get("own_match_expected")),
        "opencv_decoded": sum(1 for r in rows if r.get("opencv_text")),
        "opencv_match_expected": sum(1 for r in expected_rows if r.get("opencv_match_expected")),
        "zxing_decoded": sum(1 for r in rows if r.get("zxing_text")),
        "zxing_match_expected": sum(1 for r in expected_rows if r.get("zxing_match_expected")),
        "own_vs_zxing_both_read": len(both),
        "own_vs_zxing_agree": sum(1 for r in both if r["own_eq_zxing"]),
        "own_vs_opencv_both_read": len(both_cv),
        "own_vs_opencv_agree": sum(1 for r in both_cv if r["own_eq_opencv"]),
        "own_corrected_any": sum(1 for r in own_ok if r.get("own_corrected", 0) > 0),
        "versions": {str(v): versions.count(v) for v in sorted(set(versions))},
        "contrast": {"min": min(contrasts), "median": round(statistics.median(contrasts), 2),
                     "max": max(contrasts)} if contrasts else None,
        "module_px": {"min": min(modules), "median": round(statistics.median(modules), 2),
                      "max": max(modules)} if modules else None,
        "inverted_found": sum(1 for r in found if r.get("inverted")),
        "ms_per_image_median": round(statistics.median(r["ms"] for r in rows if "ms" in r), 1),
        "elapsed_s": round(elapsed, 1),
        "rows": rows,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    def pct(a: int, b: int) -> str:
        return f"{a}/{b} ({100 * a / b:.1f}%)" if b else "0/0"

    print(f"이미지 {len(rows)}장 · 기대 텍스트 {len(expected_rows)}장 · {elapsed:.1f}초 (중앙 {report['ms_per_image_median']}ms/장)")
    print(f"격자 판독 {pct(len(found), len(rows))} — 방법 {report['geometry_methods']}")
    print(f"기대 텍스트 일치: own {pct(report['own_match_expected'], len(expected_rows))} · "
          f"opencv {pct(report['opencv_match_expected'], len(expected_rows))} · "
          f"zxing {pct(report['zxing_match_expected'], len(expected_rows))}")
    print(f"own vs zxing (둘 다 읽음) 일치 {pct(report['own_vs_zxing_agree'], len(both))} · "
          f"own vs opencv 일치 {pct(report['own_vs_opencv_agree'], len(both_cv))}")
    print(f"own 정정 사용 {report['own_corrected_any']}장 · 반전 사진 {report['inverted_found']}장")
    print(f"버전 분포 {report['versions']}")
    print(f"명암비 {report['contrast']} · 모듈px {report['module_px']}")
    print(f"→ {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
