#!/usr/bin/env python3
"""토큰 보정 — tiktoken 이 없는 환경에서 쓰는 '글자 수 ≈ 토큰' 계수를 실제 툴 정의로 잰다.

    python3 tools/token_calibration.py

툴 정의 1,400여 개(공개 스펙 4종)를 cl100k_base 로 세고, 글자/토큰 비를 계산한다.
"""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tool_budget import plan, sizing, spec  # noqa: E402

CACHE = ROOT / "tools" / ".cache"


def main() -> int:
    if not sizing.exact_available():
        print("tiktoken 이 없습니다 — pip install tiktoken 후 다시 실행하세요.")
        return 1
    rows, ratios, per_tool_tokens = [], [], []
    for path in sorted(CACHE.glob("*")):
        if path.suffix not in {".json", ".yaml", ".yml"}:
            continue
        try:
            shield = spec.load(path.read_text(encoding="utf-8"), source=path.name)
        except Exception as exc:
            print(f"  건너뜀 {path.name}: {exc}")
            continue
        chosen = plan.plan_all(shield)
        ratios.append(chosen.cost.chars / max(1, chosen.cost.tokens))
        per_tool_tokens.extend(chosen.cost.per_tool)
        rows.append({"file": path.name, "operations": len(shield.operations),
                     "chars": chosen.cost.chars, "tokens": chosen.cost.tokens,
                     "chars_per_token": round(chosen.cost.chars / max(1, chosen.cost.tokens), 3)})
        print(f"  {path.name}: 글자 {chosen.cost.chars:,} · 토큰 {chosen.cost.tokens:,} · "
              f"{chosen.cost.chars / max(1, chosen.cost.tokens):.3f} 자/토큰")
    if not rows:
        print("잰 스펙이 없습니다 — tools/corpus_probe.py 를 먼저 실행하세요.")
        return 1
    median = statistics.median(ratios)
    payload = {
        "measured": len(per_tool_tokens),
        "files": rows,
        "median_chars_per_token": round(median, 3),
        "mean_chars_per_token": round(sum(ratios) / len(ratios), 3),
        "fallback_constant": sizing.FALLBACK_CHARS_PER_TOKEN,
        "per_tool_tokens_median": statistics.median(per_tool_tokens),
        "per_tool_tokens_p90": sorted(per_tool_tokens)[int(len(per_tool_tokens) * 0.9)],
        "per_tool_tokens_max": max(per_tool_tokens),
    }
    out = ROOT / "tools" / "token-calibration.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"중앙값 {median:.3f} 자/토큰 · 툴 {len(per_tool_tokens):,}개 · 폴백 상수 {sizing.FALLBACK_CHARS_PER_TOKEN}")
    print(f"→ {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
