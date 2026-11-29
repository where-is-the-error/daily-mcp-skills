#!/usr/bin/env python3
"""실제 공개 스펙으로 잰다 — 툴 개수·토큰·전략별 비용·걸린 규칙.

    python3 tools/corpus_probe.py            # 내려받아 재고 tools/corpus-result.json 에 남긴다
    python3 tools/corpus_probe.py --offline  # 이미 받아 둔 것만

스펙 파일은 tools/.cache/ 에만 두고 저장소에 넣지 않는다 (저장소에는 결과 JSON 만).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tool_budget import check, plan, rules, spec  # noqa: E402

CACHE = ROOT / "tools" / ".cache"

SPECS = [
    ("petstore-v3", "https://petstore3.swagger.io/api/v3/openapi.json"),
    ("petstore-v2", "https://petstore.swagger.io/v2/swagger.json"),
    ("spotify", "https://raw.githubusercontent.com/APIs-guru/openapi-directory/main/APIs/spotify.com/1.0.0/openapi.yaml"),
    ("github-rest", "https://raw.githubusercontent.com/github/rest-api-description/main/descriptions/api.github.com/api.github.com.json"),
]


def fetch(name: str, url: str, offline: bool = False) -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / (url.rsplit("/", 1)[-1] if name not in url else f"{name}.json")
    if not path.exists() and not offline:
        print(f"  내려받는 중: {url}")
        request = urllib.request.Request(url, headers={"User-Agent": "tool-budget-corpus/0.1"})
        with urllib.request.urlopen(request, timeout=180) as response:
            path.write_bytes(response.read())
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--out", default=str(ROOT / "tools" / "corpus-result.json"))
    args = parser.parse_args(argv)

    rows, skipped = [], []
    for name, url in SPECS:
        path = fetch(name, url, args.offline)
        if not path.exists():
            skipped.append(f"{name}: 내려받지 못했습니다")
            continue
        started = time.time()
        try:
            shield = spec.load(path.read_text(encoding="utf-8"), source=name)
        except Exception as exc:
            skipped.append(f"{name}: {type(exc).__name__} {exc}")
            continue
        all_plan = plan.plan_all(shield)
        auto_plan = plan.auto(shield)
        result = check.run(shield)
        counts: dict[str, int] = {}
        for finding in result.findings:
            counts[finding.rule] = counts.get(finding.rule, 0) + 1
        rows.append({
            "name": name,
            "title": shield.title,
            "flavor": shield.flavor,
            "operations": len(shield.operations),
            "tags": len(shield.operations_by_tag()),
            "tools_all": all_plan.cost.tools,
            "chars_all": all_plan.cost.chars,
            "tokens_all": all_plan.cost.tokens,
            "tokens_exact": all_plan.cost.tokens_exact,
            "share_all": round(all_plan.cost.share_of_window, 4),
            "grouped": {"tools": plan.build("grouped", shield).cost.tools,
                        "tokens": plan.build("grouped", shield).cost.tokens},
            "hybrid": {"tools": plan.build("hybrid", shield).cost.tools,
                       "tokens": plan.build("hybrid", shield).cost.tokens},
            "meta": {"tools": plan.build("meta", shield).cost.tools,
                     "tokens": plan.build("meta", shield).cost.tokens},
            "auto": {"strategy": auto_plan.strategy, "tools": auto_plan.cost.tools,
                     "tokens": auto_plan.cost.tokens, "typed": plan.typed_operations(auto_plan),
                     "fits": not (auto_plan.over_tools or auto_plan.over_tokens)},
            "score": result.score,
            "verdict": result.verdict,
            "rules_hit": len({f.rule for f in result.findings}),
            "findings": len(result.findings),
            "top_rules": sorted(counts.items(), key=lambda kv: -kv[1])[:6],
            "skipped_rules": list(result.skipped),
            "seconds": round(time.time() - started, 2),
        })
        print(f"  {name}: 조작 {rows[-1]['operations']:,} · 툴 {rows[-1]['tools_all']:,} · "
              f"토큰 {rows[-1]['tokens_all']:,} · auto {rows[-1]['auto']['strategy']} · "
              f"{rows[-1]['score']}/100 {rows[-1]['verdict']}")

    payload = {
        "measured": time.strftime("%Y-%m-%d %H:%M:%S"),
        "rule_count": rules.counts(),
        "budget": {"tools": plan.sizing.DEFAULT_BUDGET_TOOLS, "tokens": plan.sizing.DEFAULT_BUDGET_TOKENS},
        "rows": rows,
        "skipped": skipped,
    }
    Path(args.out).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"→ {args.out}")
    return 0 if rows else 1


if __name__ == "__main__":
    raise SystemExit(main())
