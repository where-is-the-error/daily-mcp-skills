#!/usr/bin/env python3
"""자체 왕복 실측 — 이 패키지 인코더 → 이미지 → (격자 리더 · OpenCV · zxing-cpp).

    python3 tools/roundtrip_probe.py [--out work/roundtrip-report.json] [--n 120]

1) 무작위 페이로드(URL·글자·한글·숫자·WiFi·vCard)를 정정 수준·배율·여백을 바꿔 PNG 로
   만들고, 이 패키지 리더와 OpenCV·zxing-cpp가 같은 내용을 읽는지 센다.
2) 정정 여유 실험: 각 심볼의 정정 한도 t 코드워드를 골라 그 비트 모듈을 뒤집고,
   격자 디코더가 원문을 되찾고 몇 개를 고쳤다고 보고하는지 센다.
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

from qr_guard import decoder, encoder, reader, render, spec  # noqa: E402
from qr_guard.payload import build_payload  # noqa: E402


def data_cell_order(version: int) -> list[tuple[int, int]]:
    """Matrix cells in the order the bits of the interleaved codewords are placed."""
    _, reserved = encoder._place_function_patterns(version)
    n = spec.version_size(version)
    cells: list[tuple[int, int]] = []
    right = n - 1
    while right >= 1:
        if right == 6:
            right = 5
        upward = ((right + 1) & 2) == 0
        for step in range(n):
            row = n - 1 - step if upward else step
            for offset in range(2):
                col = right - offset
                if not reserved[row][col]:
                    cells.append((row, col))
        right -= 2
    return cells


def corrupt_codewords(sym, count: int, rng: random.Random) -> int:
    """Flip one module bit of `count` distinct interleaved codewords; returns bits flipped."""
    cells = data_cell_order(sym.version)
    n_codewords = spec.total_codewords(sym.version)
    picked = rng.sample(range(n_codewords), count)
    flipped = 0
    for cw in picked:
        bit = rng.randrange(8)
        row, col = cells[cw * 8 + bit]
        sym.matrix[row][col] = not sym.matrix[row][col]
        flipped += 1
    return flipped


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--n", type=int, default=120)
    parser.add_argument("--out", default=str(ROOT / "work" / "roundtrip-report.json"))
    args = parser.parse_args()
    rng = random.Random(333)
    payloads = [
        "https://ex.kr/", "https://example.com/pierrot/show?id=42",
        "https://example.com/" + "x" * rng.randrange(5, 60),
        "삐에로 공연 안내 — 2026년 12월", "HELLO WORLD 123", "010-3156-8044",
        "0" * rng.randrange(1, 60), "".join(rng.choice(string.ascii_letters + " -_") for _ in range(180)),
        build_payload("wifi", {"ssid": "pierrot", "password": "secret1234"}),
        build_payload("vcard", {"fn": "김삐에로", "tel": "010-3156-8044", "email": "a@b.co"}),
        build_payload("geo", {"lat": 37.3438, "lon": 126.7998}),
    ]
    for _ in range(args.n):
        choice = rng.randrange(6)
        if choice == 0:
            payloads.append("https://example.com/" + "".join(rng.choice(string.ascii_lowercase + string.digits)
                                                            for _ in range(rng.randrange(3, 80))))
        elif choice == 1:
            payloads.append("".join(rng.choice(string.ascii_letters + string.digits + " .:-_/")
                                    for _ in range(rng.randrange(1, 260))))
        elif choice == 2:
            payloads.append("".join(rng.choice("0123456789") for _ in range(rng.randrange(1, 120))))
        elif choice == 3:
            payloads.append("".join(rng.choice("가나다라마바사아자차카타파하 한글 테스트 QR ") for _ in range(rng.randrange(2, 40))))
        elif choice == 4:
            payloads.append("".join(rng.choice(string.ascii_uppercase + string.digits + " $%*+-./:") for _ in range(rng.randrange(3, 120))))
        else:
            payloads.append(build_payload("url", {"url": f"https://ex.kr/{rng.randrange(10**6)}"}))

    rows = []
    agreed = 0
    compared_three = 0
    opencv_read = opencv_wrong = zxing_wrong = 0
    for index, text in enumerate(payloads):
        ecc = rng.choice("LMQH")
        scale = rng.randrange(3, 11)
        border = rng.choice([0, 1, 2, 4, 4, 4, 6])
        try:
            sym = encoder.encode(text, ecc=ecc)
        except ValueError:
            continue
        img = render.matrix_to_image(sym.matrix, scale=scale, border=border)
        result = reader.read_image(img)
        d = result.decode
        rec = {
            "i": index, "ecc": ecc, "version": sym.version, "mode": sym.mode, "scale": scale,
            "border": border, "found": result.geometry.found,
            "own_ok": d.own_ok, "own_text_ok": d.text == text,
            "opencv_ok": d.opencv_text == text, "zxing_ok": d.zxing_text == text,
            "corrected": d.corrected,
        }
        rows.append(rec)
        if d.opencv_text is not None:
            opencv_read += 1
            opencv_wrong += 1 if d.opencv_text != text else 0
        if d.zxing_text is not None and d.zxing_text != text:
            zxing_wrong += 1
        texts = [t for t in (d.text if d.own_ok else None, d.opencv_text, d.zxing_text) if t is not None]
        if texts:
            compared_three += 1
            if all(t == text for t in texts):
                agreed += 1

    # Damage tolerance: corrupt exactly t codewords and see if the grid decoder repairs them.
    damage_trials = []
    for trial in range(24):
        ecc = rng.choice("LMQH")
        version = rng.choice([1, 2, 3, 4, 5, 6, 8, 10])
        text = "D" + str(trial)
        sym = encoder.encode(text, ecc=ecc, version=version)
        t = spec.correctable_codewords(version, ecc)
        if t == 0:
            continue
        corrupt_codewords(sym, t, rng)
        res = decoder.decode_matrix(sym.matrix, ecc, sym.mask)
        damage_trials.append({"version": version, "ecc": ecc, "t": t, "ok": res.ok,
                              "text_ok": res.text == text, "corrected": res.corrected,
                              "max_per_block": max(res.block_errors) if res.block_errors else 0})
    rng2 = random.Random(444)
    miscorrect = 0
    for trial in range(16):
        ecc = rng2.choice("LMQH")
        version = rng2.choice([1, 2, 3, 4])
        text = "O" + str(trial)
        sym = encoder.encode(text, ecc=ecc, version=version)
        t = spec.correctable_codewords(version, ecc)
        if t == 0:
            continue
        corrupt_codewords(sym, t + 1, rng2)
        res = decoder.decode_matrix(sym.matrix, ecc, sym.mask)
        if res.ok and res.text != text:
            miscorrect += 1

    report = {
        "payloads_tested": len(rows),
        "geometry_found": sum(1 for r in rows if r["found"]),
        "own_text_ok": sum(1 for r in rows if r["own_text_ok"]),
        "opencv_text_ok": sum(1 for r in rows if r["opencv_ok"]),
        "zxing_text_ok": sum(1 for r in rows if r["zxing_ok"]),
        "opencv_read": opencv_read, "opencv_wrong": opencv_wrong,
        "zxing_wrong": zxing_wrong,
        "all_decoders_same_payload": f"{agreed}/{compared_three}",
        "versions": {str(v): sum(1 for r in rows if r["version"] == v) for v in sorted({r["version"] for r in rows})},
        "modes": {m: sum(1 for r in rows if r["mode"] == m) for m in sorted({r["mode"] for r in rows})},
        "damage_within_capacity": {
            "trials": len(damage_trials),
            "recovered": sum(1 for d in damage_trials if d["text_ok"]),
            "corrected_equals_t": sum(1 for d in damage_trials if d["corrected"] == d["t"]),
            "detail": damage_trials,
        },
        "damage_one_over_capacity": {"trials": 16, "miscorrected_to_valid_other_text": miscorrect},
        "misses": [r for r in rows if not r["own_text_ok"]][:20],
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"왕복 {len(rows)}개 — 격자 판독 {report['geometry_found']} · own 원문 일치 {report['own_text_ok']} · "
          f"zxing {report['zxing_text_ok']}(틀림 {zxing_wrong}) · opencv 읽음 {opencv_read} 중 틀림 {opencv_wrong} · "
          f"읽은 디코더끼리 같은 내용 {agreed}/{compared_three}")
    d = report["damage_within_capacity"]
    print(f"정정 한도 t 코드워드 손상: {d['recovered']}/{d['trials']} 복구 · corrected==t {d['corrected_equals_t']}/{d['trials']}")
    print(f"한도+1 코드워드 손상 16회 중 다른 글로 잘못 고친 횟수 {miscorrect}")
    print(f"→ {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
