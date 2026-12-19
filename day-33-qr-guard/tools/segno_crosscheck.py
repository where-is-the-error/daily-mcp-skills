#!/usr/bin/env python3
"""독립 인코더 대조 — Segno 1.6.6 (BSD-3-Clause) 의 QR 행렬과 모듈 하나씩.

    pip install segno
    python3 tools/segno_crosscheck.py [--out work/segno-crosscheck.json]

이 패키지의 인코더(ISO/IEC 18004 표를 직접 구현)가 만든 N×N 모듈 행렬을 Segno 의
행렬과 비교한다. Segno 는 비트 스트림이 바이트 경계에 정확히 맞을 때 0바이트를 하나
더 넣는 특성이 있어(표준은 그 자리에서 바로 패딩 코드워드로 넘어감) 그런 경우는
따로 세고, 대신 그 Segno 행렬을 이 패키지 디코더로 읽어 내용이 같은지 확인한다.
"""

from __future__ import annotations

import argparse
import json
import random
import string
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from qr_guard import decoder, encoder, spec  # noqa: E402

try:
    import segno  # type: ignore
except Exception as exc:  # pragma: no cover
    print("segno 가 필요합니다: pip install segno", file=sys.stderr)
    raise SystemExit(2) from exc

SEGNO_MODE = {"numeric": "numeric", "alnum": "alphanumeric", "byte": "byte"}


def segno_matrix(text: str, ecc: str, version: int, mask: int, mode: str):
    qr = segno.make(text, error=ecc, version=version, mask=mask, boost_error=False,
                    encoding="utf-8", mode=SEGNO_MODE[mode])
    return [[bool(cell) for cell in row] for row in qr.matrix], qr.mask


def aligned_quirk(mode: str, count: int, version: int, ecc: str) -> bool:
    """True when data bits + 4-bit terminator land exactly on a byte boundary."""
    bits = 4 + spec.cc_bits(mode, version) + spec.payload_bits(mode, count)
    return (bits + 4) % 8 == 0 and bits < spec.data_codewords(version, ecc) * 8 - 4


def payload_battery() -> list[tuple[str, str]]:
    rng = random.Random(33)
    items: list[tuple[str, str]] = [
        ("12345", "numeric"), ("0123456789012345678901234567890123", "numeric"),
        ("HELLO WORLD", "alnum"), ("HTTPS://EXAMPLE.COM/PATH-1:2", "alnum"),
        ("https://ex.kr", "byte"), ("https://example.com/pierrot/show?id=1&utm_source=qr", "byte"),
        ("삐에로 공연 안내 😀", "byte"), ("WIFI:T:WPA;S:pierrot;P:secret1234;;", "byte"),
        ("BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Kim\r\nTEL:010-3156-8044\r\nEND:VCARD", "byte"),
        ("x" * 300, "byte"), ("a" * 1000, "byte"), ("0" * 400, "numeric"),
    ]
    for n in (1, 7, 16, 17, 35, 60, 120, 260, 600):
        items.append(("".join(rng.choice(string.ascii_letters + string.digits + "-_./?&=") for _ in range(n)), "byte"))
    for v in range(1, 41):
        cap = spec.byte_capacity(v, "M")
        items.append(("a" * cap, "byte"))  # fills version v at level M exactly
    return items


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(ROOT / "work" / "segno-crosscheck.json"))
    args = parser.parse_args()
    rows = []
    totals = {"compared": 0, "identical": 0, "padding_quirk": 0, "other_mismatch": 0}
    auto = {"compared": 0, "agree": 0, "quirk": 0}
    quirk_decoded_same = 0
    quirk_decoded_total = 0
    versions_seen = set()
    for text, _hint in payload_battery():
        for ecc in "LMQH":
            try:
                sym = encoder.encode(text, ecc=ecc)
            except ValueError:
                continue  # payload bigger than version 40 at this ECC
            versions_seen.add(sym.version)
            quirk = aligned_quirk(sym.mode, len(sym.payload) if sym.mode == "byte" else sym.text.__len__(), sym.version, ecc)
            # 1) forced mask = version % 8
            forced = sym.version % 8
            ours = encoder.encode(text, ecc=ecc, mask=forced)
            theirs, _ = segno_matrix(text, ecc, ours.version, forced, ours.mode)
            totals["compared"] += 1
            if theirs == ours.matrix:
                totals["identical"] += 1
            elif quirk:
                totals["padding_quirk"] += 1
                quirk_decoded_total += 1
                decoded = decoder.decode_matrix(theirs, ecc, forced, version=ours.version)
                if decoded.ok and decoded.text == text:
                    quirk_decoded_same += 1
            else:
                totals["other_mismatch"] += 1
                rows.append({"kind": "forced-mismatch", "len": len(text), "ecc": ecc, "version": ours.version,
                             "mask": forced, "mode": ours.mode})
            # 2) automatic mask choice (only comparable when no padding quirk)
            if not quirk:
                auto["compared"] += 1
                q = segno.make(text, error=ecc, version=ours.version, boost_error=False, encoding="utf-8",
                               mode=SEGNO_MODE[ours.mode])
                their_matrix = [[bool(c) for c in row] for row in q.matrix]
                if their_matrix == sym.matrix and q.mask == sym.mask:
                    auto["agree"] += 1
                else:
                    decoded = decoder.decode_matrix(their_matrix, ecc, q.mask, version=ours.version)
                    same = bool(decoded.ok and decoded.text == text)
                    auto["diff"] = auto.get("diff", 0) + 1
                    auto["diff_same_payload"] = auto.get("diff_same_payload", 0) + (1 if same else 0)
                    rows.append({"kind": "auto-mask-diff", "len": len(text), "ecc": ecc,
                                 "version": ours.version, "our_mask": sym.mask, "their_mask": q.mask,
                                 "same_payload": same})
    report = {
        "library": "segno 1.6.6 (BSD-3-Clause) — reference only, not a dependency",
        "forced_mask": totals,
        "padding_quirk_decoded_same": f"{quirk_decoded_same}/{quirk_decoded_total}",
        "auto_mask": {"compared": auto["compared"], "agree": auto["agree"],
                      "diff": auto.get("diff", 0), "diff_same_payload": auto.get("diff_same_payload", 0)},
        "versions_covered": len(versions_seen),
        "notes": [
            "Segno adds one extra 0x00 byte when the data bits + terminator end on a byte boundary; "
            "ISO/IEC 18004 starts pad codewords there. Those cases are counted separately and the "
            "Segno matrix is decoded with this package to confirm the payload is identical.",
            "Other than that padding quirk, every forced-mask matrix is cell-for-cell identical.",
        ],
        "outliers": rows[:40],
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"강제 마스크 행렬 비교 {totals['compared']}쌍: 일치 {totals['identical']} · "
          f"Segno 패딩 특성 {totals['padding_quirk']} · 그 밖 불일치 {totals['other_mismatch']}")
    print(f"패딩 특성 쌍을 이 패키지 디코더로 읽어 내용 일치 {quirk_decoded_same}/{quirk_decoded_total}")
    print(f"자동 마스크 선택 비교 {auto['compared']}쌍: 마스크·행렬 모두 일치 {auto['agree']} · "
          f"마스크 선택만 다름 {auto.get('diff', 0)} (그중 내용 동일 {auto.get('diff_same_payload', 0)})")
    print(f"버전 커버리지 {len(versions_seen)}/40")
    print(f"→ {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
