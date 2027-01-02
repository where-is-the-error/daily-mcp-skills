#!/usr/bin/env python3
"""공개 코퍼스 실측 — GitHub 에서 모은 redis.conf · .acl 파일을 채점한다 (원문은 저장소에 넣지 않음).

    python3 tools/corpus_probe.py --corpus /path/to/corpus --out work/corpus-report.json

코퍼스 배치:
    corpus/conf/<name>   redis.conf 파일들
    corpus/acl/<name>    *.acl 파일들
    corpus/manifest.json  [{"kind": "conf"|"acl", "repo", "path", "sha", "file"}]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from redis_guard.audit import audit_paths  # noqa: E402
from redis_guard.bundle import parse_acl_text  # noqa: E402
from redis_guard.commands import load_db  # noqa: E402
from redis_guard.conf import parse_config_file  # noqa: E402


def looks_like_redis_acl(path: Path) -> bool:
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if not lines:
        return False
    user_lines = [l for l in lines if l.lower().startswith("user ")]
    if not user_lines:
        return False
    # mosquitto · authelia 같은 다른 ACL 형식 거르기: Redis ACL 토큰이 하나라도 있어야 한다
    return any(any(tok.startswith(("@", "~", "%", "&", "+", "-", "#", ">")) for tok in l.split()[2:])
               for l in user_lines)


def probe_conf(dirpath: Path) -> dict:
    audit = audit_paths([dirpath])
    return audit


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", default="/workspace/.tmp-day47/corpus")
    ap.add_argument("--out", default=str(ROOT / "work" / "corpus-report.json"))
    args = ap.parse_args(argv)
    corpus = Path(args.corpus)
    db = load_db()
    manifest = json.loads((corpus / "manifest.json").read_text(encoding="utf-8"))
    conf_entries = [m for m in manifest if m["kind"] == "conf"]
    acl_entries = [m for m in manifest if m["kind"] == "acl"]

    conf_rows = []
    t0 = time.perf_counter()
    conf_fail = 0
    total_directives = 0
    verdicts = Counter()
    rule_counts = Counter()
    severity_counts = Counter()
    for m in conf_entries:
        fp = corpus / "conf" / m["file"]
        if not fp.exists():
            continue
        try:
            a = time.perf_counter()
            doc = parse_config_file(fp, db=db)
            r = audit_paths([fp])
            ms = (time.perf_counter() - a) * 1000
        except Exception as exc:  # noqa: BLE001
            conf_fail += 1
            conf_rows.append({"repo": m["repo"], "path": m["path"], "error": str(exc)[:200]})
            continue
        total_directives += len(doc.directives)
        verdicts[r.verdict] += 1
        severity_counts.update(r.counts)
        c = Counter(f.rule for f in r.findings)
        rule_counts.update(c)
        conf_rows.append({"repo": m["repo"], "path": m["path"], "score": r.score, "verdict": r.verdict,
                          "counts": r.counts, "directives": len(doc.directives),
                          "includes": len(doc.includes), "ms": round(ms, 2),
                          "rules": dict(c)})
    conf_time = time.perf_counter() - t0

    acl_rows = []
    acl_redis_like = 0
    acl_clean = 0
    acl_block = 0
    acl_comment_files = 0
    acl_rule_counts = Counter()
    for m in acl_entries:
        fp = corpus / "acl" / m["file"]
        if not fp.exists():
            continue
        text = fp.read_text(encoding="utf-8", errors="replace")
        is_redis = looks_like_redis_acl(fp)
        doc = parse_acl_text(text, name=fp.name, db=db)
        blocks = [i for i in doc.issues if i.rule in ("acl-file-comment-line", "acl-file-not-user-line",
                                                      "acl-file-duplicate-user", "acl-file-syntax")]
        for u in doc.entries:
            blocks.extend(u.errors)
        if is_redis:
            acl_redis_like += 1
            if blocks:
                acl_block += 1
            else:
                acl_clean += 1
            if doc.comments:
                acl_comment_files += 1
            for i in doc.issues:
                acl_rule_counts[i.rule] += 1
            for u in doc.entries:
                for e in u.errors:
                    acl_rule_counts[e.rule] += 1
        acl_rows.append({"repo": m["repo"], "path": m["path"], "redis_like": is_redis,
                         "users": len(doc.entries), "issues": len(doc.issues),
                         "comment_lines": len(doc.comments), "blocks": len(blocks),
                         "rules": sorted({i.rule for i in doc.issues} | {e.rule for u in doc.entries for e in u.errors})})

    report = {
        "generated_by": "tools/corpus_probe.py",
        "conf": {
            "files": len(conf_rows), "errors": conf_fail, "directives": total_directives,
            "verdicts": dict(verdicts), "severities": dict(severity_counts),
            "median_ms": round(sorted(r["ms"] for r in conf_rows if "ms" in r)[len([r for r in conf_rows if "ms" in r]) // 2], 2) if conf_rows else 0,
            "total_ms": round(conf_time * 1000, 1),
            "top_rules": rule_counts.most_common(20),
            "top_scores": sorted([r for r in conf_rows if "score" in r], key=lambda r: -r["score"])[:5],
            "worst_scores": sorted([r for r in conf_rows if "score" in r], key=lambda r: r["score"])[:5],
        },
        "acl": {
            "files": len(acl_rows), "redis_like": acl_redis_like, "clean": acl_clean, "blocked": acl_block,
            "comment_files": acl_comment_files, "top_rules": acl_rule_counts.most_common(20),
        },
        "conf_rows": conf_rows,
        "acl_rows": acl_rows,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("conf", "acl")}, ensure_ascii=False, indent=2)[:3000])
    print("written", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
