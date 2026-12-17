#!/usr/bin/env python3
"""예제 시연 — before(0점) → CSS 만 고치기 → after(100점), 그 사이에 무엇이 사라졌나.

    python3 tools/demo.py

숫자는 `work/demo.json` 에 남는다 — README·릴스·캡션은 이 파일의 값을 그대로 쓴다.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from font_guard import fix as fix_mod
from font_guard import report
from font_guard.audit import audit_site
from font_guard.site import Site

HERE = Path(__file__).resolve().parent.parent
EXAMPLES = HERE / "examples"
OUT = HERE / "work"


def audit(folder: Path):
    return audit_site(Site.load(folder / "fonts.css", html_path=folder / "index.html"))


def main() -> int:
    before = audit(EXAMPLES / "before")
    after = audit(EXAMPLES / "after")
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "fixed.css"
        site = before.site
        text, changes = fix_mod.build_css(site)
        target.write_text(text, encoding="utf-8")
        css_only = audit_site(Site.load(target, html_path=str(EXAMPLES / "before" / "index.html"),
                                        base_dir=EXAMPLES / "before"))
    diff_all = before.compare(after)
    diff_css = before.compare(css_only)
    data = {
        "before": before.summary(),
        "after": after.summary(),
        "css_only": css_only.summary(),
        "before_rules": before.rules_hit(),
        "after_rules": after.rules_hit(),
        "css_only_fixed": diff_css["fixed"],
        "css_only_remaining": diff_css["remaining"],
        "css_changes": changes,
        "all_fixed": diff_all["fixed"],
        "block_count": before.counts["block"],
        "warn_count": before.counts["warn"],
        "note_count": before.counts["note"],
        "coverage_before": before.coverage(),
        "coverage_after": after.coverage(),
        "table": report.table_report(before),
    }
    OUT.mkdir(exist_ok=True)
    (OUT / "demo.json").write_text(json.dumps(data, ensure_ascii=False, indent=2),
                                  encoding="utf-8")
    print(report.audit_report(before, per_area=4))
    print()
    print(f"CSS 만 고치면: {diff_css['before_score']}/100 {diff_css['before_verdict']} → "
          f"{diff_css['after_score']}/100 {diff_css['after_verdict']} "
          f"(사라진 규칙 {len(diff_css['fixed'])}종, 남은 {len(diff_css['remaining'])}종)")
    print("  사라짐: " + ", ".join(diff_css["fixed"]))
    print("  남음: " + ", ".join(diff_css["remaining"]))
    print()
    print(f"after: {after.summary()['score']}/100 {after.verdict_label} "
          f"(막음 {after.counts['block']} · 주의 {after.counts['warn']} · 참고 {after.counts['note']}) "
          f"· 덮음 {after.coverage() * 100:.1f}%")
    print("after 남은 참고: " + ", ".join(sorted({f.rule for f in after.findings})))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
