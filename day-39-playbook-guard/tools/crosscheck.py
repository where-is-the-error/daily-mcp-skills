#!/usr/bin/env python3
"""독립 구현과 대조 — ansible-core `--syntax-check` · ansible-lint 와 playbook-guard 를 나란히.

    python3 tools/crosscheck.py \
        --corpus /workspace/.tmp-day39/corpus_raw \
        --ansible-bin /workspace/.tmp-day39/venv/bin \
        --out work/crosscheck.json

① `ansible-playbook --syntax-check`: 실제 ansible-core 가 그 플레이북을 읽는가 ↔ 우리가 parse 차단 규칙을 냈는가.
② `ansible-lint --offline -f json`: 겹치는 규칙에서 같은 파일을 지적하는가 (파일 단위).

이 스크립트는 도구를 "실행"하지만 대상 호스트에 닿지 않는다 — syntax-check 는 파싱만, lint 는 정적 검사만 한다.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import corpus_probe as CP  # noqa: E402
from playbook_guard import audit, model as M  # noqa: E402

PARSE_BLOCK_RULES = frozenset({
    "parse-yaml-invalid", "parse-multi-document", "parse-not-list", "parse-item-not-map",
    "parse-missing-hosts", "parse-unknown-play-key", "task-no-module", "task-multiple-modules",
    "module-include-removed",
})

LINT_MAP: dict[str, list[str]] = {
    "fqcn[action-core]": ["module-unqualified"],
    "fqcn[action]": ["module-unqualified"],
    "no-changed-when": ["idem-command-no-creates"],
    "command-instead-of-shell": ["module-shell-where-command"],
    "risky-shell-pipe": ["module-shell-pipe-no-pipefail"],
    "ignore-errors": ["task-ignore-errors"],
    "risky-file-permissions": ["module-file-mode-missing"],
    "risky-octal": ["yaml11-mode-octal-int", "yaml11-mode-bare-int"],
    "yaml[octal-values]": ["yaml11-mode-octal-int", "yaml11-mode-bare-int"],
    "package-latest": ["module-state-latest"],
    "no-tabs": ["parse-tab"],
    "syntax-check[unknown-module]": ["module-unknown"],
    "no-log-password": ["secret-no-log-missing", "module-user-password-plain"],
    "latest[git]": ["idem-git-head"],
}

SAMPLE_ROOTS = [
    ("examples", "before", None),
    ("examples", "after", None),
    ("ansible-examples", "language_features", None),
    ("ansible-examples", "lamp_haproxy", None),
    ("ansible-examples", "mongodb", None),
    ("ansible-examples", "windows/wamp_haproxy", None),
    ("ansible-for-devops", "lamp-infrastructure", None),
    ("ansible-for-devops", "deployments-rolling", None),
    ("ansible-for-devops", "kubernetes", None),
    ("ansible-for-devops", "elk/provisioning/web", None),
    ("internet-pi", ".", None),
    ("ansible-role-nginx", ".", None),
    ("hardened-images", "config", None),
    ("kubespray", "tests/cloud_playbooks", None),
    ("kubespray", "contrib/os-services", None),
]


def _env(bin_dir: Path) -> dict:
    env = dict(os.environ)
    env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
    env["ANSIBLE_FORCE_COLOR"] = "0"
    env["NO_COLOR"] = "1"
    env["ANSIBLE_LOCAL_TEMP"] = "/workspace/.tmp-day39/ansible-tmp"
    env["ANSIBLE_REMOTE_TEMP"] = "/workspace/.tmp-day39/ansible-tmp"
    env["ANSIBLE_HOME"] = "/workspace/.ansible"
    env.pop("ANSIBLE_CONFIG", None)
    return env


def run_syntax(bin_dir: Path, cwd: Path, playbook: str, inventory: str | None) -> dict:
    cmd = [str(bin_dir / "ansible-playbook"), "--syntax-check", "-i", inventory or "localhost,",
           playbook]
    t0 = time.time()
    try:
        r = subprocess.run(cmd, cwd=str(cwd), env=_env(bin_dir), capture_output=True, text=True,
                           timeout=60)
    except subprocess.TimeoutExpired:
        return {"ok": False, "rc": -1, "err": "timeout", "ms": 60000}
    out = (r.stdout + "\n" + r.stderr)
    lines = [ln for ln in out.splitlines() if ln.strip() and "Cryptography" not in ln
             and "cryptography.hazmat" not in ln and "WARNING: PATH" not in ln]
    first_err = ""
    for ln in lines:
        if "ERROR" in ln or "error" in ln.lower():
            first_err = ln.strip()
            break
    if not first_err and r.returncode != 0 and lines:
        first_err = lines[-1].strip()
    return {"ok": r.returncode == 0, "rc": r.returncode, "err": first_err[:300],
            "ms": round((time.time() - t0) * 1000)}


def classify_err(text: str) -> str:
    low = text.lower()
    if "couldn't resolve module/action" in low or "couldn't resolve module" in low:
        return "module/collection 없음"
    if "role" in low and ("not found" in low or "could not find" in low or "couldn't find" in low
                          or "was not found" in low):
        return "역할 없음"
    if "syntax error" in low or "yaml" in low or "mapping values" in low or "while parsing" in low:
        return "YAML/문법"
    if "no playbook was found" in low or "the playbook" in low:
        return "플레이북 없음"
    return "기타"


def syntax_part(corpus: Path, bin_dir: Path, examples: bool) -> dict:
    rows: list[dict] = []
    agreed = disagree_ours_fail = disagree_ans_fail = 0
    categories: collections.Counter = collections.Counter()
    ms: list[int] = []

    def check_project(root: Path, playbooks: list[Path], label: str, base: Path) -> None:
        nonlocal agreed, disagree_ours_fail, disagree_ans_fail
        project = M.Project()
        try:
            M.load_project_dir(project, root)
            M.build_plays(project, only_playbooks={p.relative_to(root).as_posix() for p in playbooks})
            result = audit.audit_project(project)
        except Exception as exc:  # pragma: no cover
            rows.append({"project": label, "error": str(exc)})
            return
        inventory = project.inventory_files[0].rel if project.inventory_files else None
        by_file = collections.defaultdict(set)
        for f in result.findings:
            if f.severity == "block" and f.rule in PARSE_BLOCK_RULES and f.file:
                by_file[f.file].add(f.rule)
        # 프로젝트에 묶음 밖 역할·모르는 모듈이 있으면 ansible 이 실패해도 그건 환경 탓
        project_hold = {f.rule for f in result.findings if f.rule in
                        ("dep-role-not-in-bundle", "module-unknown", "dep-ref-dynamic")}
        owners: dict[str, set[str]] = collections.defaultdict(set)
        for play in project.plays:
            owners[play.file].add(play.file)
            for task in play.tasks + play.handlers:
                owners[play.file].add(task.file)
        for pb in playbooks:
            rel = pb.relative_to(root).as_posix()
            touched = owners.get(rel, {rel})
            rules_hit = set().union(*[by_file.get(f, set()) for f in touched]) if touched else set()
            ours_block = bool(rules_hit)
            ans = run_syntax(bin_dir, root, rel, inventory)
            ms.append(ans["ms"])
            if ours_block == (not ans["ok"]):
                agreed += 1
                outcome = "agree"
            elif ours_block and ans["ok"]:
                disagree_ours_fail += 1
                outcome = "ours_block_ansible_ok"
            else:
                disagree_ans_fail += 1
                cat = classify_err(ans["err"])
                categories[cat] += 1
                outcome = "ours_ok_ansible_fail"
            rows.append({"project": label, "playbook": rel, "ours_block": ours_block,
                         "ours_rules": sorted(rules_hit), "ansible_ok": ans["ok"],
                         "ansible_err": ans["err"], "outcome": outcome,
                         "project_holds": sorted(project_hold)})

    if examples:
        base = ROOT / "examples"
        for name in ("before", "after"):
            root = base / name
            pbs = [root / "site.yml"]
            # 프로젝트 전체를 읽되 플레이북은 site.yml 만 — playbooks 목록에 site.yml
            project = M.Project()
            M.load_project_dir(project, root)
            M.build_plays(project)
            result = audit.audit_project(project)
            by_file = collections.defaultdict(set)
            for f in result.findings:
                if f.severity == "block" and f.rule in PARSE_BLOCK_RULES and f.file:
                    by_file[f.file].add(f.rule)
            ans = run_syntax(bin_dir, root, "site.yml", "inventory/hosts.ini")
            ours_block = bool(by_file.get("site.yml"))
            outcome = "agree" if ours_block == (not ans["ok"]) else (
                "ours_block_ansible_ok" if ours_block else "ours_ok_ansible_fail")
            if outcome == "agree":
                agreed += 1
            elif outcome == "ours_block_ansible_ok":
                disagree_ours_fail += 1
            else:
                disagree_ans_fail += 1
                categories[classify_err(ans["err"])] += 1
            rows.append({"project": f"examples/{name}", "playbook": "site.yml",
                         "ours_block": ours_block, "ours_rules": sorted(by_file.get("site.yml", [])),
                         "ansible_ok": ans["ok"], "ansible_err": ans["err"], "outcome": outcome,
                         "project_holds": sorted({f.rule for f in result.findings if f.rule in
                                                  ("dep-role-not-in-bundle", "module-unknown")})})

    if corpus.is_dir():
        for repo in sorted(p for p in corpus.iterdir() if p.is_dir()):
            playbooks = []
            for path in sorted(repo.rglob("*.y*ml")):
                if ".git" in path.parts or not path.is_file():
                    continue
                if CP.is_playbook(path):
                    playbooks.append(path)
            roots: dict[Path, list[Path]] = collections.defaultdict(list)
            for pb in playbooks:
                roots[CP.project_root(pb, repo)].append(pb)
            for root, pbs in sorted(roots.items()):
                check_project(root, pbs, f"{repo.name}/{root.relative_to(repo)}".replace("/.", ""), repo)
    total = len([r for r in rows if "outcome" in r])
    env_limited = 0
    true_disagree: list[dict] = []
    for r in rows:
        if r.get("outcome") == "ours_ok_ansible_fail":
            if r.get("project_holds") or "couldn't resolve module/action" in r.get("ansible_err", ""):
                env_limited += 1
                r["outcome"] = "env_limited"
            else:
                true_disagree.append({"project": r["project"], "playbook": r["playbook"],
                                      "err": r["ansible_err"]})
    comparable = total - env_limited
    return {
        "total": total, "agreed": agreed, "env_limited": env_limited,
        "disagree_ours_block": disagree_ours_fail, "disagree_ansible_fail": disagree_ans_fail,
        "true_disagree": true_disagree,
        "comparable": comparable,
        "agreement_pct": round(100 * agreed / total, 1) if total else None,
        "agreement_pct_comparable": round(100 * agreed / comparable, 1) if comparable else None,
        "ansible_fail_categories": dict(categories.most_common()),
        "median_ms": sorted(ms)[len(ms) // 2] if ms else None,
        "rows": rows,
    }


def _lint_issue_files(items: list[dict]) -> dict[str, set[str]]:
    out: dict[str, set[str]] = collections.defaultdict(set)
    for item in items:
        name = item.get("check_name") or ""
        path = (item.get("location") or {}).get("path") or ""
        path = path.replace("\\", "/").lstrip("./")
        if path.startswith("/"):
            try:
                path = str(Path(path).relative_to(Path.cwd()))
            except ValueError:
                pass
        out[name].add(path)
    return out


def lint_part(corpus: Path, bin_dir: Path) -> dict:
    rows: list[dict] = []
    per_rule: dict[str, dict] = collections.defaultdict(lambda: {"lint_files": set(), "our_files": set()})
    our_rule_to_lint: dict[str, list[str]] = collections.defaultdict(list)
    for lint_name, our_rules in LINT_MAP.items():
        for rule in our_rules:
            our_rule_to_lint[rule].append(lint_name)
    lint_total_issues = 0
    for repo_name, sub, _ in SAMPLE_ROOTS:
        if repo_name == "examples":
            root = ROOT / "examples" / sub
        elif repo_name == "kubespray":
            root = corpus / "kubespray" / sub
        else:
            root = corpus / repo_name / sub if sub != "." else corpus / repo_name
        if not root.is_dir():
            continue
        label = f"{repo_name}/{sub}" if sub != "." else repo_name
        t0 = time.time()
        try:
            r = subprocess.run([str(bin_dir / "ansible-lint"), "--offline", "-f", "json"],
                               cwd=str(root), env=_env(bin_dir), capture_output=True, text=True,
                               timeout=240)
        except subprocess.TimeoutExpired:
            rows.append({"project": label, "error": "timeout"})
            continue
        try:
            items = json.loads(r.stdout) if r.stdout.strip().startswith("[") else []
        except json.JSONDecodeError:
            rows.append({"project": label, "error": "json", "stderr": r.stderr[-200:]})
            continue
        items = [i for i in items if i.get("type") == "issue"]
        lint_total_issues += len(items)
        lint_files = _lint_issue_files(items)
        project = M.Project()
        try:
            M.load_project_dir(project, root)
            M.build_plays(project)
            result = audit.audit_project(project)
        except Exception as exc:  # pragma: no cover
            rows.append({"project": label, "error": f"audit: {exc}"})
            continue
        our_files: dict[str, set[str]] = collections.defaultdict(set)
        for f in result.findings:
            if f.file:
                our_files[f.rule].add(f.file)
        overlap_detail = {}
        for lint_name, our_rules in LINT_MAP.items():
            lint_set = lint_files.get(lint_name, set())
            ours_set = set().union(*[our_files.get(rule, set()) for rule in our_rules]) if our_rules else set()
            if not lint_set and not ours_set:
                continue
            per_rule[lint_name]["lint_files"] |= lint_set
            per_rule[lint_name]["our_files"] |= ours_set
            overlap_detail[lint_name] = {"lint": len(lint_set), "ours": len(ours_set),
                                         "both": len(lint_set & ours_set)}
        rows.append({"project": label, "lint_issues": len(items), "s": round(time.time() - t0, 1),
                     "checks": dict(collections.Counter(i.get("check_name") for i in items).most_common()),
                     "overlap": overlap_detail})
    table = {}
    tot_lint = tot_our = tot_both = 0
    for lint_name, data in per_rule.items():
        lint_set, ours_set = data["lint_files"], data["our_files"]
        both = lint_set & ours_set
        tot_lint += len(lint_set); tot_our += len(ours_set); tot_both += len(both)
        table[lint_name] = {
            "ours_rules": LINT_MAP[lint_name],
            "lint_files": len(lint_set), "ours_files": len(ours_set), "both": len(both),
            "lint_only": sorted(lint_set - ours_set)[:10],
            "ours_only": sorted(ours_set - lint_set)[:10],
        }
    return {"projects": len(rows), "lint_issues_total": lint_total_issues,
            "file_pairs_lint": tot_lint, "file_pairs_ours": tot_our, "file_pairs_both": tot_both,
            "lint_coverage_pct": round(100 * tot_both / tot_lint, 1) if tot_lint else None,
            "ours_coverage_pct": round(100 * tot_both / tot_our, 1) if tot_our else None,
            "by_rule": table, "rows": rows}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", default="/workspace/.tmp-day39/corpus_raw")
    parser.add_argument("--ansible-bin", default="/workspace/.tmp-day39/venv/bin")
    parser.add_argument("--out", default=str(ROOT / "work" / "crosscheck.json"))
    parser.add_argument("--skip-syntax", action="store_true")
    parser.add_argument("--skip-lint", action="store_true")
    args = parser.parse_args(argv)
    corpus = Path(args.corpus)
    bin_dir = Path(args.ansible_bin)
    started = time.time()
    report: dict = {}
    if not args.skip_syntax:
        report["syntax"] = syntax_part(corpus, bin_dir, examples=True)
        s = report["syntax"]
        print(f"syntax-check: {s['total']}개 · 일치 {s['agreed']} · 환경 제한(역할·컬렉션 없음) {s['env_limited']} · "
              f"판정 가능 {s['comparable']}개 중 일치 {s['agreement_pct_comparable']}% · "
              f"우리만 막음 {s['disagree_ours_block']} · 진짜 불일치 {len(s['true_disagree'])} · 중앙 {s['median_ms']}ms")
    if not args.skip_lint:
        report["lint"] = lint_part(corpus, bin_dir)
        l = report["lint"]
        print(f"ansible-lint: {l['projects']}개 프로젝트 · lint 이슈 {l['lint_issues_total']} · "
              f"(규칙,파일) lint {l['file_pairs_lint']} / 우리 {l['file_pairs_ours']} / 둘 다 {l['file_pairs_both']} "
              f"→ lint 커버 {l['lint_coverage_pct']}% · 우리 커버 {l['ours_coverage_pct']}%")
        for name, row in l["by_rule"].items():
            print(f"  {name:28s} lint {row['lint_files']:3d} · 우리 {row['ours_files']:3d} · 둘 다 {row['both']:3d}")
    report["elapsed_s"] = round(time.time() - started, 1)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"elapsed {report['elapsed_s']}s → {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
