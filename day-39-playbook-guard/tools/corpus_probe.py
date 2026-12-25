#!/usr/bin/env python3
"""공개 Ansible 저장소를 내려받아 분석만 한다 — 파일은 저장소에 넣지 않는다.

    python3 tools/corpus_probe.py --corpus /workspace/.tmp-day39/corpus_raw --out work/corpus-report.json

저장소마다 플레이북 파일을 찾아, 그 플레이북이 실제로 속한 프로젝트 뿌리(가장 가까운
ansible.cfg·roles·inventory·group_vars·hosts 가 있는 상위 폴더)를 묶음으로 만든다.
묶음마다 audit 을 돌려 판정·점수·규칙 적중·YAML 1.1 함정·민감 경로를 센다.
"""
from __future__ import annotations

import argparse
import collections
import json
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from playbook_guard import audit, model as M, yaml11 as Y  # noqa: E402

MARKERS = ("ansible.cfg", "roles", "inventory", "group_vars", "host_vars", "hosts",
           "hosts.ini", "inventory.ini")


def is_playbook(path: Path) -> bool:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    if "hosts" not in text and "import_playbook" not in text:
        return False
    doc = Y.compose(text)
    if doc.root is None or doc.root.kind != "seq":
        return False
    for item in doc.root.items:
        if item.kind == "map" and (item.has("hosts") or item.has("import_playbook") or
                                   item.has("ansible.builtin.import_playbook")):
            return True
    return False


def project_root(playbook: Path, repo_root: Path) -> Path:
    """가장 가까운 ansible.cfg·roles·inventory… 가 있는 상위 폴더. 없으면 플레이북의 폴더.
    플레이북이 `../` 로 묶음 밖을 가리키면(테스트·molecule) 저장소 뿌리를 쓴다."""
    try:
        if "../" in playbook.read_text(encoding="utf-8", errors="replace"):
            return repo_root
    except OSError:
        pass
    d = playbook.parent
    for _ in range(5):
        for marker in MARKERS:
            if (d / marker).exists():
                if any("../" in f.read_text(encoding="utf-8", errors="replace")
                       for f in d.glob("*.y*ml") if f.is_file()):
                    return repo_root
                return d
        if d == repo_root or d.parent == d:
            break
        d = d.parent
    return repo_root


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", default="/workspace/.tmp-day39/corpus_raw")
    parser.add_argument("--out", default=str(ROOT / "work" / "corpus-report.json"))
    parser.add_argument("--limit-repos", type=int, default=0)
    args = parser.parse_args(argv)
    corpus = Path(args.corpus).expanduser()
    if not corpus.is_dir():
        raise SystemExit(f"코퍼스 폴더가 없습니다: {corpus}")

    started = time.time()
    report: dict = {"corpus": str(corpus), "repos": {}, "totals": {}}
    all_rule_hits: collections.Counter = collections.Counter()
    all_area_hits: collections.Counter = collections.Counter()
    verdicts: collections.Counter = collections.Counter()
    scores: list[int] = []
    counts_total = collections.Counter()
    sensitive_by_area: collections.Counter = collections.Counter()
    parse_issue_rules: collections.Counter = collections.Counter()
    trap_rules: collections.Counter = collections.Counter()
    unknown_modules: collections.Counter = collections.Counter()
    file_kinds: collections.Counter = collections.Counter()
    timings: list[float] = []

    repos = sorted(p for p in corpus.iterdir() if p.is_dir())
    if args.limit_repos:
        repos = repos[: args.limit_repos]
    for repo in repos:
        repo_t0 = time.time()
        playbooks = []
        for path in sorted(repo.rglob("*.y*ml")):
            if ".git" in path.parts or not path.is_file():
                continue
            if is_playbook(path):
                playbooks.append(path)
        roots: dict[Path, list[Path]] = collections.defaultdict(list)
        for pb in playbooks:
            roots[project_root(pb, repo)].append(pb)
        repo_report = {"playbooks": len(playbooks), "projects": len(roots), "rows": []}
        root_list = sorted(roots.keys())
        for root_path, pbs in sorted(roots.items(), key=lambda kv: -len(kv[1])):
            t0 = time.time()
            project = M.Project()
            owned = {pb.relative_to(root_path).as_posix() for pb in pbs}
            try:
                M.load_project_dir(project, root_path)
                M.build_plays(project, only_playbooks=owned)
                result = audit.audit_project(project)
            except Exception as exc:  # pragma: no cover — 코퍼스 방어
                repo_report["rows"].append({"root": str(root_path.relative_to(repo)),
                                            "error": f"{type(exc).__name__}: {exc}"})
                continue
            dt = time.time() - t0
            timings.append(dt)
            for f in project.files:
                file_kinds[f.kind] += 1
            verdicts[result.verdict] += 1
            scores.append(result.score)
            counts_total.update(result.counts)
            all_area_hits.update({k: v for k, v in result.area_counts.items() if v})
            for f in result.findings:
                all_rule_hits[f.rule] += 1
                if f.rule.startswith(("parse-", "yaml11-")):
                    parse_issue_rules[f.rule] += 1
                if f.rule.startswith(("sens-", "yaml11-")):
                    trap_rules[f.rule] += 1
                if f.rule == "module-unknown":
                    unknown_modules[f.detail.split("`")[1] if "`" in f.detail else f.detail] += 1
                if f.rule.startswith("sens-"):
                    sensitive_by_area[audit.RULES[f.rule].id] += 1
            repo_report["rows"].append({
                "root": str(root_path.relative_to(repo)) or ".",
                "playbooks": len(pbs),
                "files": len(project.files),
                "roles": len(project.roles),
                "plays": len(project.plays),
                "tasks": len(project.all_tasks()),
                "handlers": len(project.all_handlers()),
                "score": result.score,
                "verdict": result.verdict,
                "counts": dict(result.counts),
                "ms": round(dt * 1000),
            })
        repo_report["elapsed_s"] = round(time.time() - repo_t0, 1)
        report["repos"][repo.name] = repo_report

    total_rows = [row for r in report["repos"].values() for row in r["rows"] if "error" not in row]
    total_plays = sum(row["plays"] for row in total_rows)
    total_tasks = sum(row["tasks"] for row in total_rows)
    total_handlers = sum(row["handlers"] for row in total_rows)
    total_roles = sum(row["roles"] for row in total_rows)
    total_playbooks = sum(row["playbooks"] for row in total_rows)
    report["totals"] = {
        "repos": len(report["repos"]),
        "projects": len(total_rows),
        "errors": sum(1 for r in report["repos"].values() for row in r["rows"] if "error" in row),
        "playbooks": total_playbooks,
        "plays": total_plays,
        "tasks": total_tasks,
        "handlers": total_handlers,
        "roles": total_roles,
        "files": sum(file_kinds.values()),
        "file_kinds": dict(file_kinds),
        "verdicts": dict(verdicts),
        "score_median": statistics.median(scores) if scores else None,
        "score_mean": round(statistics.mean(scores), 1) if scores else None,
        "score_max": max(scores) if scores else None,
        "scores_hist": {str(b): sum(1 for s in scores if b <= s < b + 10) for b in range(0, 100, 10)},
        "counts": dict(counts_total),
        "top_rules": all_rule_hits.most_common(40),
        "top_blocks": [(r, n) for r, n in all_rule_hits.most_common(200)
                       if audit.RULES[r].severity == "block"][:20],
        "area_hits": all_area_hits.most_common(),
        "yaml11_and_parse": dict(parse_issue_rules.most_common()),
        "sensitive_by_rule": dict(sensitive_by_area.most_common()),
        "unknown_modules": unknown_modules.most_common(15),
        "ms_per_project_median": round(statistics.median(timings) * 1000) if timings else None,
        "ms_per_project_mean": round(statistics.mean(timings) * 1000) if timings else None,
        "elapsed_s": round(time.time() - started, 1),
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    t = report["totals"]
    print(f"projects {t['projects']} · playbooks {t['playbooks']} · plays {t['plays']} · tasks {t['tasks']} · "
          f"handlers {t['handlers']} · roles {t['roles']} · errors {t['errors']}")
    print(f"verdicts {t['verdicts']} · score median {t['score_median']} · max {t['score_max']}")
    print(f"counts {t['counts']}")
    print(f"top rules {t['top_rules'][:12]}")
    print(f"top blocks {t['top_blocks'][:10]}")
    print(f"yaml11/parse {t['yaml11_and_parse']}")
    print(f"sensitive {t['sensitive_by_rule']}")
    print(f"unknown modules {t['unknown_modules'][:8]}")
    print(f"median {t['ms_per_project_median']}ms/project · elapsed {t['elapsed_s']}s → {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
