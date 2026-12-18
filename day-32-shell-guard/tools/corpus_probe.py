#!/usr/bin/env python3
"""공개 셸 스크립트를 내려받아 재고, **저장소에는 넣지 않는다.**

    python3 tools/corpus_probe.py --repos 8 --per-repo 30
    python3 tools/corpus_probe.py --local /path/to/scripts   # 이미 받아 둔 폴더

내려받은 파일은 `work/corpus/` 에만 두고(=`git archive` 에 안 들어간다), 결과 요약은
`work/corpus-report.json` 에 쓴다. 원본 코드를 저장소에 복사하지 않는다.
"""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from shell_guard.audit import audit  # noqa: E402

REPOS = [
    "nvm-sh/nvm",
    "pyenv/pyenv",
    "docker/docker",
    "kubernetes/kubernetes",
    "git/git",
    "rbenv/rbenv",
    "aws/aws-cli",
    "koalaman/shellcheck",
]

MAX_BYTES = 200_000


def _gh(args: list[str]) -> str:
    result = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip())
    return result.stdout


def list_scripts(repo: str, limit: int) -> list[tuple[str, str]]:
    """(path, blob url) — 저장소 트리에서 .sh 를 고른다."""
    sha = _gh(["api", f"repos/{repo}/commits/HEAD", "--jq", ".sha"]).strip()
    tree = json.loads(_gh(["api", f"repos/{repo}/git/trees/{sha}?recursive=1"]))
    files = [(item["path"], item["url"]) for item in tree.get("tree", [])
             if item["type"] == "blob" and item["path"].endswith((".sh", ".bash"))
             and 40 < item.get("size", 0) < MAX_BYTES]
    files.sort(key=lambda pair: pair[0])
    step = max(1, len(files) // limit)
    return files[::step][:limit]


def download(repo: str, path: str, blob_url: str) -> str | None:
    raw = f"https://raw.githubusercontent.com/{repo}/HEAD/{path}"
    try:
        with urllib.request.urlopen(raw, timeout=30) as response:
            return response.read().decode("utf-8", errors="replace")
    except Exception:
        return None


def fetch_corpus(repos: int, per_repo: int, target: Path) -> list[Path]:
    target.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []
    for repo in REPOS[:repos]:
        try:
            files = list_scripts(repo, per_repo)
        except Exception as exc:  # pragma: no cover - 네트워크
            print(f"건너뜀 {repo}: {exc}", file=sys.stderr)
            continue
        for path, blob in files:
            text = download(repo, path, blob)
            if text is None:
                continue
            name = repo.replace("/", "__") + "__" + path.replace("/", "_")
            out = target / name
            out.write_text(text, encoding="utf-8")
            saved.append(out)
        print(f"{repo}: {len(files)}개", file=sys.stderr)
    return saved


def probe(paths: list[Path]) -> dict:
    rows = []
    totals = {"files": 0, "errors": 0, "commands": 0, "lines": 0}
    scores: list[int] = []
    verdicts: dict[str, int] = {}
    rule_counts: dict[str, int] = {}
    severities = {"block": 0, "warn": 0, "note": 0}
    timing: list[float] = []
    for path in paths:
        text = path.read_text(encoding="utf-8", errors="replace")
        started = time.perf_counter()
        result = audit(text, str(path))
        elapsed = (time.perf_counter() - started) * 1000
        timing.append(elapsed)
        totals["files"] += 1
        totals["lines"] += result.script.line_count
        totals["commands"] += len(result.script.commands())
        if result.script.errors:
            totals["errors"] += 1
        scores.append(result.score)
        verdicts[result.verdict] = verdicts.get(result.verdict, 0) + 1
        for key, value in result.counts.items():
            severities[key] += value
        for rule in result.rules_hit:
            rule_counts[rule] = rule_counts.get(rule, 0) + 1
        rows.append({"file": path.name, "score": result.score,
                     "verdict": result.verdict, "counts": result.counts,
                     "lines": result.script.line_count, "ms": round(elapsed, 2),
                     "rules": result.rules_hit})
    top = sorted(rule_counts.items(), key=lambda pair: -pair[1])
    return {
        "totals": totals,
        "scores": {
            "median": statistics.median(scores) if scores else None,
            "mean": round(statistics.fmean(scores), 1) if scores else None,
            "min": min(scores) if scores else None,
            "max": max(scores) if scores else None,
        },
        "verdicts": verdicts,
        "severities": severities,
        "top_rules": top[:25],
        "timing_ms": {
            "median": round(statistics.median(timing), 2) if timing else None,
            "p95": round(sorted(timing)[int(len(timing) * 0.95)], 2) if timing else None,
        },
        "rows": rows,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repos", type=int, default=6)
    parser.add_argument("--per-repo", type=int, default=25)
    parser.add_argument("--local", default="")
    parser.add_argument("--out", default=str(ROOT / "work" / "corpus-report.json"))
    args = parser.parse_args(argv)

    if args.local:
        paths = sorted(Path(args.local).glob("*.sh"))
    else:
        paths = fetch_corpus(args.repos, args.per_repo, ROOT / "work" / "corpus")
    report = probe(paths)
    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: report[key] for key in
                      ("totals", "scores", "verdicts", "severities", "timing_ms")},
                     ensure_ascii=False, indent=2))
    print("상위 규칙:", ", ".join(f"{rule} {count}" for rule, count in report["top_rules"][:8]))
    print(target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
