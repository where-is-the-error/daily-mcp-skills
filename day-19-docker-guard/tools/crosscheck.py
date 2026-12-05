#!/usr/bin/env python3
"""hadolint 과 같은 파일을 두 번 재서 어긋난 자리를 센다 — 대조용. 저장소에는 안 넣는다.

    python3 tools/crosscheck.py --corpus /workspace/.tmp-day19/corpus \
        --hadolint /workspace/.tmp-day19/hadolint

hadolint 는 GPL-3.0 도구다. 여기서는 **대조에만** 쓰고 배포물에 넣지 않는다.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from collections import Counter
from pathlib import Path

from docker_guard.audit import audit_dockerfile
from docker_guard.dockerfile import parse_file

# 우리 규칙 → hadolint 규칙 (같은 것을 재는 것만)
PAIRS = [
    ({"user-root-explicit"}, {"DL3002"}, "USER root"),
    ({"apt-unpinned"}, {"DL3008"}, "apt 버전 고정"),
    ({"apt-no-clean"}, {"DL3009"}, "apt 목록 지우기"),
    ({"apk-unpinned"}, {"DL3018"}, "apk 버전 고정"),
    ({"pip-no-cache"}, {"DL3042"}, "pip --no-cache-dir"),
    ({"shell-form-cmd"}, {"DL3025"}, "CMD/ENTRYPOINT JSON"),
    ({"pipefail-missing"}, {"DL4006"}, "pipefail"),
    # DL3059 는 '붙어 있는 RUN 2개 이상(모든 스테이지)' — 우리 many-run 은 '마지막 스테이지에서 3개 이상' 이라
    # 같은 것을 재지 않는다. 표에 넣지 않는다.
]


def run_hadolint(binary: str, path: Path) -> set[str] | None:
    result = subprocess.run([binary, "--format", "json", "--no-fail", str(path)],
                            capture_output=True, text=True, timeout=60)
    if result.returncode not in {0, 1}:
        return None
    try:
        data = json.loads(result.stdout or "[]")
    except json.JSONDecodeError:
        return None
    return {item.get("code", "") for item in data if isinstance(item, dict)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", default="/workspace/.tmp-day19/corpus")
    parser.add_argument("--hadolint", default="/workspace/.tmp-day19/hadolint")
    parser.add_argument("--json", default="")
    args = parser.parse_args(argv)
    root = Path(args.corpus)
    files = sorted(p for p in root.rglob("Dockerfile*") if p.is_file())
    totals = Counter()
    per_pair = {name: Counter() for _, _, name in PAIRS}
    hadolint_codes: Counter[str] = Counter()
    unreadable = 0
    for path in files:
        codes = run_hadolint(args.hadolint, path)
        if codes is None:
            unreadable += 1
            continue
        hadolint_codes.update(codes)
        try:
            audit = audit_dockerfile(parse_file(path))
        except Exception:
            unreadable += 1
            continue
        ours = {finding.rule.id for finding in audit.findings}
        totals["files"] += 1
        for our_ids, their_ids, name in PAIRS:
            mine = bool(ours & our_ids)
            theirs = bool(codes & their_ids)
            bucket = per_pair[name]
            if mine and theirs:
                bucket["둘 다"] += 1
            elif mine:
                bucket["우리만"] += 1
            elif theirs:
                bucket["hadolint만"] += 1
            else:
                bucket["둘 다 아님"] += 1
    print(f"파일 {totals['files']}개 · hadolint/읽기 실패 {unreadable}개")
    print(f"{'규칙':<18} {'둘 다':>5} {'우리만':>6} {'hadolint만':>10} {'둘 다 아님':>9} {'일치율':>7}")
    for _, _, name in PAIRS:
        bucket = per_pair[name]
        total = sum(bucket.values())
        agree = (bucket["둘 다"] + bucket["둘 다 아님"]) / total * 100 if total else 0
        print(f"{name:<18} {bucket['둘 다']:>5} {bucket['우리만']:>6} {bucket['hadolint만']:>10} "
              f"{bucket['둘 다 아님']:>9} {agree:>6.1f}%")
    print()
    print("hadolint 가 잡은 규칙 (상위 10): " +
          ", ".join(f"{code} {count}" for code, count in hadolint_codes.most_common(10)))
    if args.json:
        Path(args.json).write_text(json.dumps(
            {"files": totals["files"], "unreadable": unreadable,
             "pairs": {name: dict(bucket) for name, bucket in per_pair.items()},
             "hadolint_codes": dict(hadolint_codes)}, ensure_ascii=False, indent=1),
            encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
