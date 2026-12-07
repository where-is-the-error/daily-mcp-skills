#!/usr/bin/env python3
"""실측 — 공개 견본을 재고, 작은 공개 저장소를 실제로 감사하고, python-dotenv 와 대조한다.

    python3 tools/measure.py

결과는 work/measure.json 에 쓰고, 요약만 화면에 낸다. (저장소에 데이터는 넣지 않는다)
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from env_guard import keys as K  # noqa: E402
from env_guard.audit import audit  # noqa: E402
from env_guard.dotenv import parse_dotenv  # noqa: E402
from env_guard.project import load_project  # noqa: E402
from env_guard.rules import RULES  # noqa: E402

WORK = Path(__file__).resolve().parent.parent / "work"
CORPUS = WORK / "corpus"
REPOS = WORK / "repos"


def corpus_stats(index: dict) -> dict:
    files = []
    for entry in index["popular"]:
        for f in entry.get("files", []):
            path = WORK / f["saved"]
            if not path.exists():
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            layer = parse_dotenv(text, f["path"], "example")
            keys = [e for e in layer.entries if not e.has("no-equals")]
            empty = [e for e in keys if e.has("empty")]
            secret_values = [e for e in keys if e.value and K.looks_like_secret(e.value)]
            url_creds = [e for e in keys if e.value and K.has_url_credentials(e.value)]
            public_secret = [e for e in keys if K.public_prefix(e.key)
                             and K.is_loosely_secret_name(e.key) and not K.is_publishable(e.key)]
            comments = sum(1 for line in text.splitlines() if line.strip().startswith("#"))
            files.append({
                "repo": entry["repo"], "path": f["path"], "keys": len(keys), "empty": len(empty),
                "secret_values": len(secret_values), "url_creds": len(url_creds),
                "public_secret": len(public_secret), "duplicates": len(layer.meta.get("duplicates", [])),
                "export": sum(1 for e in keys if e.has("export")),
                "lowercase": sum(1 for e in keys if e.has("lowercase")),
                "comments": comments, "lines": len(text.splitlines()),
                "crlf": bool(layer.meta.get("crlf")), "bom": bool(layer.meta.get("bom")),
                "unquoted_hash": sum(1 for e in keys if e.has("inline-comment")),
                "stars": entry.get("stars"), "license": entry.get("license"),
            })
    total_keys = sum(f["keys"] for f in files)
    return {
        "files": files,
        "repos": len(files),
        "keys": total_keys,
        "empty": sum(f["empty"] for f in files),
        "files_with_empty": sum(1 for f in files if f["empty"]),
        "files_with_secret": sum(1 for f in files if f["secret_values"]),
        "secret_values": sum(f["secret_values"] for f in files),
        "files_with_url_creds": sum(1 for f in files if f["url_creds"]),
        "url_creds": sum(f["url_creds"] for f in files),
        "public_secret": sum(f["public_secret"] for f in files),
        "files_with_public_secret": sum(1 for f in files if f["public_secret"]),
        "files_with_duplicates": sum(1 for f in files if f["duplicates"]),
        "files_with_export": sum(1 for f in files if f["export"]),
        "files_without_comments": sum(1 for f in files if f["comments"] == 0),
        "median_keys": sorted(f["keys"] for f in files)[len(files) // 2] if files else 0,
        "max_keys": max((f["keys"] for f in files), default=0),
    }


def repo_audits(index: dict) -> dict:
    rows = []
    for item in index["small"]:
        root = REPOS / item["repo"].replace("/", "__")
        if not root.exists():
            continue
        proj = load_project(root)
        result = audit(proj)
        used = proj.used_keys()
        declared = proj.declared_keys()
        undocumented = sorted(k for k in used - declared if k not in _runtime())
        rows.append({
            "repo": item["repo"], "stars": item.get("stars"), "license": item.get("license"),
            "files": len(proj.files), "layers": len(proj.layers),
            "doc_keys": len(proj.doc_keys()), "used_keys": len(used), "required": len(result.required),
            "undocumented": undocumented, "score": result.score, "verdict": result.verdict,
            "blocks": result.counts["block"], "warns": result.counts["warn"], "infos": result.counts["info"],
            "rules": [f.rule for f in result.findings],
        })
    agg = {
        "repos": len(rows),
        "with_docs": sum(1 for r in rows if r["doc_keys"]),
        "used_keys": sum(r["used_keys"] for r in rows),
        "undocumented": sum(len(r["undocumented"]) for r in rows),
        "repos_with_undocumented": sum(1 for r in rows if r["undocumented"]),
        "blocks": sum(r["blocks"] for r in rows),
        "warns": sum(r["warns"] for r in rows),
        "top_rules": Counter(rule for r in rows for rule in r["rules"]).most_common(12),
    }
    return {"rows": rows, "summary": agg}


def _runtime() -> set[str]:
    from env_guard.rules import RUNTIME_KEYS
    return RUNTIME_KEYS


def crosscheck(index: dict) -> dict:
    try:
        from dotenv import dotenv_values
    except ImportError:
        return {"error": "python-dotenv 없음"}
    files = 0
    total = matched = 0
    diffs = []
    for entry in index["popular"]:
        for f in entry.get("files", []):
            path = WORK / f["saved"]
            if not path.exists():
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            ours = {e.key for e in parse_dotenv(text, f["path"], "example").entries if not e.has("no-equals")}
            try:
                theirs = set(dotenv_values(stream=_Stream(text)).keys())
            except Exception as exc:  # pragma: no cover - 대조용
                diffs.append({"repo": entry["repo"], "error": str(exc)[:80]})
                continue
            files += 1
            total += len(ours | theirs)
            matched += len(ours & theirs)
            if ours != theirs:
                diffs.append({"repo": entry["repo"], "only_ours": sorted(ours - theirs)[:5],
                              "only_dotenv": sorted(theirs - ours)[:5]})
    return {"files": files, "keys_union": total, "matched": matched,
            "ratio": round(matched / total, 4) if total else 0, "diffs": diffs}


class _Stream:
    def __init__(self, text: str):
        self.text = text
        self.pos = 0

    def read(self, size: int = -1) -> str:
        if size < 0:
            out = self.text[self.pos:]
            self.pos = len(self.text)
            return out
        out = self.text[self.pos:self.pos + size]
        self.pos += len(out)
        return out


def main() -> int:
    index = json.loads((CORPUS / "index.json").read_text())
    stats = corpus_stats(index)
    audits = repo_audits(index)
    cross = crosscheck(index)
    result = {"corpus": stats, "audits": audits, "crosscheck": cross}
    (WORK / "measure.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"① 공개 견본 {stats['repos']}개 파일 · 키 {stats['keys']}개 (중앙값 {stats['median_keys']}, 최대 {stats['max_keys']})")
    print(f"   빈 값 {stats['empty']}개 / {stats['files_with_empty']}개 파일")
    print(f"   비밀처럼 보이는 값: {stats['secret_values']}개 / {stats['files_with_secret']}개 파일")
    print(f"   URL 안 자격증명: {stats['url_creds']}개 / {stats['files_with_url_creds']}개 파일")
    print(f"   공개 접두사에 비밀 이름: {stats['public_secret']}개 / {stats['files_with_public_secret']}개 파일")
    print(f"   중복 키 있는 파일 {stats['files_with_duplicates']} · export 있는 파일 {stats['files_with_export']}")
    print(f"   주석 없는 파일 {stats['files_without_comments']}")
    print()
    s = audits["summary"]
    print(f"② 작은 공개 저장소 {s['repos']}곳 감사 — 견본 있는 곳 {s['with_docs']}")
    print(f"   코드가 읽는 키 {s['used_keys']}개 중 문서에 없는 키 {s['undocumented']}개 "
          f"({s['undocumented'] / s['used_keys'] * 100:.1f}%) · 그런 저장소 {s['repos_with_undocumented']}곳")
    print(f"   막음 {s['blocks']} · 주의 {s['warns']}")
    print("   많이 걸린 규칙: " + ", ".join(f"{r}×{n}" for r, n in s["top_rules"][:6]))
    print()
    if "error" in cross:
        print("③ python-dotenv 대조: " + cross["error"])
    else:
        print(f"③ python-dotenv 와 키 집합 대조 — {cross['files']}개 파일 {cross['keys_union']}개 중 "
              f"{cross['matched']}개 일치 ({cross['ratio'] * 100:.2f}%) · 다른 파일 {len(cross['diffs'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
