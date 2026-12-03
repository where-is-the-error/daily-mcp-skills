#!/usr/bin/env python3
"""교차 확인 — 같은 것을 두 방법으로 세어, 파서가 조용히 틀리지 않았는지 본다.

    python3 tools/crosscheck.py --dir /tmp/corpus

세는 것
  1. `uses:` 줄을 정규식으로 센 수  ↔  파서가 만든 액션 수
  2. jobs: 아래 잡 이름을 줄 모양으로 센 수  ↔  파서의 잡 수
  3. 걸린 규칙의 줄 번호가 파일 안인지, 주입 규칙이면 그 줄에 정말 ${{ 가 있는지

정규식은 파서와 다른 길로 세므로, 둘이 같으면 '한쪽만의 착각'이 아니다.
(둘 다 틀릴 수 있는 경우 — 예: 여러 줄에 걸친 문자열 — 는 README 의 한계에 적었다.)
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ci_guard.audit import audit_file  # noqa: E402

USES_LINE = re.compile(r"^\s*(?:-\s*)?uses:\s*['\"]?([^'\"\s#]+)", re.MULTILINE)
JOB_LINE = re.compile(r"^  ([A-Za-z0-9_-]+):\s*$", re.MULTILINE)
JOBS_BLOCK = re.compile(r"^jobs:\s*$", re.MULTILINE)


def count_job_lines(text: str) -> int:
    match = JOBS_BLOCK.search(text)
    if not match:
        return 0
    rest = text[match.end():]
    end = re.search(r"^[A-Za-z_][A-Za-z0-9_-]*:", rest, re.MULTILINE)
    block = rest[: end.start()] if end else rest
    return len(JOB_LINE.findall(block))
INJECT_RULES = {"inject-title", "inject-body", "inject-branch", "inject-dispatch",
                "inject-inputs", "inject-matrix", "inject-output", "inject-env-file",
                "inject-unquoted"}


def check_file(path: Path) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    result = audit_file(path)
    wf = result.workflow

    regex_uses = len(USES_LINE.findall(text))
    parsed_uses = len([1 for _, step in wf.steps if step.uses]) + len(
        [1 for job in wf.jobs.values() if job.uses])

    regex_jobs = count_job_lines(text)
    parsed_jobs = len(wf.jobs)

    lines = text.splitlines()
    bad_lines = []
    for finding in result.findings:
        if finding.line < 1 or finding.line > max(1, len(lines)):
            bad_lines.append((finding.rule.id, finding.line, "파일 밖"))
            continue
        if finding.rule.id in INJECT_RULES:
            window = "\n".join(lines[finding.line - 1: finding.line + 1])
            if "${{" not in window:
                bad_lines.append((finding.rule.id, finding.line, "${{ 없음"))

    return {
        "file": path.name,
        "regex_uses": regex_uses,
        "parsed_uses": parsed_uses,
        "uses_match": regex_uses == parsed_uses,
        "regex_jobs": regex_jobs,
        "parsed_jobs": parsed_jobs,
        "jobs_match": regex_jobs == parsed_jobs,
        "findings": len(result.findings),
        "bad_lines": bad_lines,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", required=True)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--show", type=int, default=8, help="어긋난 파일을 몇 개 보여 줄지")
    args = parser.parse_args(argv)

    directory = Path(args.dir)
    files = sorted(f for f in directory.iterdir() if f.is_file() and f.suffix in {".yml", ".yaml"})
    reports = [check_file(path) for path in files]

    uses_ok = sum(1 for r in reports if r["uses_match"])
    jobs_ok = sum(1 for r in reports if r["jobs_match"])
    total_regex_uses = sum(r["regex_uses"] for r in reports)
    total_parsed_uses = sum(r["parsed_uses"] for r in reports)
    total_regex_jobs = sum(r["regex_jobs"] for r in reports)
    total_parsed_jobs = sum(r["parsed_jobs"] for r in reports)
    bad_lines = [r for r in reports if r["bad_lines"]]
    total_findings = sum(r["findings"] for r in reports)

    summary = {
        "files": len(reports),
        "uses_regex": total_regex_uses,
        "uses_parsed": total_parsed_uses,
        "uses_files_match": f"{uses_ok}/{len(reports)}",
        "jobs_regex": total_regex_jobs,
        "jobs_parsed": total_parsed_jobs,
        "jobs_files_match": f"{jobs_ok}/{len(reports)}",
        "findings": total_findings,
        "findings_with_bad_line": sum(len(r["bad_lines"]) for r in reports),
        "mismatched_files": [r["file"] for r in reports if not r["uses_match"] or not r["jobs_match"]],
    }

    if args.json:
        print(json.dumps({"summary": summary, "files": reports}, ensure_ascii=False, indent=2))
        return 0 if not bad_lines else 1

    print(f"파일 {summary['files']}개")
    print(f"uses: 정규식 {total_regex_uses:,} · 파서 {total_parsed_uses:,} · "
          f"일치 {summary['uses_files_match']} 파일")
    print(f"jobs: 정규식 {total_regex_jobs:,} · 파서 {total_parsed_jobs:,} · "
          f"일치 {summary['jobs_files_match']} 파일")
    print(f"걸린 규칙 {total_findings:,}건 · 줄 번호가 이상한 것 {summary['findings_with_bad_line']}건")
    mismatched = [r for r in reports if not r["uses_match"] or not r["jobs_match"]]
    if mismatched:
        print("")
        print("어긋난 파일 (대개 주석·여러 줄 문자열 안의 uses:)")
        for report in mismatched[: args.show]:
            print(f"  {report['file']}: uses {report['regex_uses']}↔{report['parsed_uses']} · "
                  f"jobs {report['regex_jobs']}↔{report['parsed_jobs']}")
    if bad_lines:
        print("")
        print("줄 번호가 이상한 규칙")
        for report in bad_lines[: args.show]:
            print(f"  {report['file']}: {report['bad_lines'][:3]}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
