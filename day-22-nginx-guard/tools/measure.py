#!/usr/bin/env python3
"""공개 코퍼스 실측 — 파서 충실도(독립 구현 대조)와 규칙이 실제 설정에서 무엇을 잡는지.

    python3 tools/measure.py

1. `crossplane`(독립 nginx 파서)과 우리 파서의 지시어 트리를 파일마다 비교한다.
2. 각 파일을 감사해 점수·판정·규칙 적중을 센다. `http` 없이 server 조각만 있는
   파일은 `http { ... }` 로 감싸서 본다(줄 번호는 +1, README 에 적음).
3. `include` 는 펼치지 않는다 — 남의 저장소 안 파일이라 우리에게는 없다.

결과는 `work/measure.json` 에 남는다.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import crossplane  # noqa: E402

from nginx_guard.audit import audit  # noqa: E402
from nginx_guard.model import build  # noqa: E402
from nginx_guard.parser import Loaded, ConfigFile, load, parse_text  # noqa: E402
from nginx_guard.rules import RULES  # noqa: E402

CORPUS = ROOT / "work" / "corpus"

TRAPS = [
    "add-header-inheritance", "add-header-no-always", "alias-traversal", "alias-slash-mismatch",
    "proxy-pass-uri-regex", "hsts-missing", "tls-old-protocol", "tls-weak-ciphers",
    "auth-no-limit-req", "upstream-single-no-backup", "try-files-named-missing",
    "server-name-conflict", "upload-body-default", "root-in-location-doubles",
    "x-forwarded-for-overwrite", "host-header-http-host", "tls-listen-http2-deprecated",
    "worker-connections-low", "cors-duplicate", "sse-buffering-on",
]


def _norm(arg: str) -> str:
    return arg.replace("\\ ", " ")


def shape_ours(directives) -> list:
    out = []
    for d in directives:
        if d.name.endswith("_by_lua_block"):
            out.append((d.name, ("<lua>",), None))  # Lua 본문은 nginx 문법이 아니다
        else:
            out.append((d.name, tuple(_norm(a) for a in d.args), shape_ours(d.block) if d.block is not None else None))
    return out


def shape_crossplane(directives) -> list:
    out = []
    for d in directives:
        if str(d.get("directive", "")).endswith("_by_lua_block"):
            out.append((d.get("directive"), ("<lua>",), None))
        else:
            out.append((d.get("directive"), tuple(_norm(a) for a in (d.get("args") or [])),
                        shape_crossplane(d["block"]) if isinstance(d.get("block"), list) else None))
    return out


def count_all(directives) -> int:
    return sum(1 + (count_all(d.block) if d.block else 0) for d in directives)


def wrapped_model(path: Path):
    loaded = load(path, follow_includes=False)
    tree = loaded.directives
    if not any(d.name == "http" for d in tree):
        text = path.read_text(encoding="utf-8", errors="replace")
        if any(d.name == "location" for d in tree):
            wrapped = "http {\nserver {\nlisten 80;\n" + text + "\n}\n}\n"
            shift = 3
        else:
            wrapped = "http {\n" + text + "\n}\n"
            shift = 1
        tree, errors = parse_text(wrapped, str(path))
        loaded = Loaded(str(path), str(path.parent), tree,
                        [ConfigFile(str(path), text, tree)], [], list(errors))
        loaded.line_shift = shift  # type: ignore[attr-defined]
    return build(loaded)


def main() -> int:
    index = json.loads((CORPUS / "index.json").read_text(encoding="utf-8"))
    files = index["files"]
    rows = []
    mismatches = []
    crossplane_fail = []
    parse_errors = []
    rule_counter: Counter[str] = Counter()
    verdict_counter: Counter[str] = Counter()
    files_with_server = 0
    total_directives = 0

    for entry in files:
        path = ROOT / entry["file"]
        text = path.read_text(encoding="utf-8", errors="replace")
        ours, errors = parse_text(text, str(path))
        total_directives += count_all(ours)
        if errors:
            parse_errors.append({"file": entry["file"], "errors": [str(e) for e in errors[:3]]})
        try:
            parsed = crossplane.parse(str(path), check_ctx=False, check_args=False,
                                      single=True, catch_errors=True, comments=False)
            if parsed.get("status") != "ok" or not parsed["config"][0].get("parsed"):
                crossplane_fail.append({"file": entry["file"],
                                        "status": parsed.get("status"),
                                        "errors": parsed["config"][0].get("errors", [])[:2]})
                crossplane_ok = False
            else:
                crossplane_ok = True
                if shape_ours(ours) != shape_crossplane(parsed["config"][0]["parsed"]):
                    mismatches.append({"file": entry["file"]})
        except Exception as exc:  # pragma: no cover - 외부 라이브러리
            crossplane_fail.append({"file": entry["file"], "status": "exception", "errors": [str(exc)]})
            crossplane_ok = False

        try:
            model = wrapped_model(path)
            result = audit(model)
        except Exception as exc:  # pragma: no cover - 방어
            rows.append({"file": entry["file"], "repo": entry["repo"], "error": str(exc)})
            continue
        if model.servers:
            files_with_server += 1
        for finding in result.findings:
            rule_counter[finding.rule] += 1
        verdict_counter[result.verdict] += 1
        rows.append({
            "file": entry["file"], "repo": entry["repo"], "bytes": entry["bytes"],
            "directives": count_all(ours), "score": result.score, "verdict": result.verdict,
            "counts": result.counts, "rules": sorted({f.rule for f in result.findings}),
            "crossplane": crossplane_ok,
        })

    compared = len([row for row in rows if row.get("crossplane")])
    summary = {
        "files": len(files), "repos": len({entry["repo"] for entry in files}),
        "directives": total_directives,
        "parsed_without_error": len(files) - len(parse_errors),
        "crossplane_compared": compared,
        "crossplane_equal": compared - len(mismatches),
        "crossplane_failed": len(crossplane_fail),
        "files_with_server": files_with_server,
        "verdicts": dict(verdict_counter),
        "rules": dict(rule_counter.most_common()),
        "traps": {trap: rule_counter.get(trap, 0) for trap in TRAPS},
    }

    out = {"summary": summary, "mismatches": mismatches, "crossplane_fail": crossplane_fail,
           "parse_errors": parse_errors, "rows": rows}
    (ROOT / "work" / "measure.json").write_text(json.dumps(out, ensure_ascii=False, indent=2),
                                                encoding="utf-8")

    print(f"공개 저장소 {summary['repos']}곳 · 설정 {summary['files']}개 · 지시어 {total_directives:,}")
    print(f"우리 파서: 오류 없이 읽은 파일 {summary['parsed_without_error']}/{summary['files']}")
    print(f"독립 구현(crossplane {getattr(crossplane, '__version__', '')}) 대조: "
          f"{summary['crossplane_equal']}/{compared} 동일 "
          f"(crossplane 이 못 읽은 파일 {len(crossplane_fail)})")
    print(f"server 블록이 있는 파일 {files_with_server}/{len(files)}")
    print(f"판정: " + ", ".join(f"{k} {v}" for k, v in verdict_counter.items()))
    print("\n많이 걸린 규칙")
    for rule, count in rule_counter.most_common(14):
        print(f"  {count:>4}  {rule:<36} {RULES[rule].title if rule in RULES else ''}")
    print("\n대표 함정")
    for trap in TRAPS:
        if rule_counter.get(trap):
            print(f"  {rule_counter[trap]:>4}  {trap}")
    if mismatches:
        print("\ncrossplane 과 다른 파일")
        for row in mismatches[:10]:
            print("  -", row["file"])
    if crossplane_fail:
        print("\ncrossplane 이 읽지 못한 파일")
        for row in crossplane_fail[:10]:
            print("  -", row["file"], row.get("status"))
    print("\n낮은 점수")
    for row in sorted([r for r in rows if "score" in r], key=lambda r: r["score"])[:8]:
        print(f"  {row['score']:>3}/100 {row['verdict']:<3} {row['file']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
