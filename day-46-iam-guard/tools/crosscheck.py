#!/usr/bin/env python3
"""독립 구현 대조 — 같은 코퍼스를 policyuniverse · parliament · iam-dataset 플래그로 다시 잰다.

    python3 tools/crosscheck.py --corpus /path/to/iam-dataset/aws/managedpolicies \
        --dataset /path/to/iam-dataset --out work/crosscheck.json

대조 항목
  1. policyuniverse — 문장 수·Effect·액션·리소스·주체·조건·와일드카드를 같은 문서에서 각각 읽어 비교
  2. 액션 우주 — 우리 액션 표(2027-01-01) vs policyuniverse data.json vs parliament iam_definition.json
  3. 와일드카드 펼침 — 같은 패턴(s3:Get* …)을 두 도구가 각각 펼쳐 액션 집합 비교
  4. parliament — 독립 린터의 UNKNOWN_ACTION·UNKNOWN_PREFIX·RESOURCE_STAR 와 우리 판정 비교
  5. iam-dataset 메타 플래그 — privesc·unknown_actions·malformed 와 우리 판정 비교

스냅샷 날짜가 서로 달라(우리 2027-01-01 · policyuniverse 2023-11 · parliament 더 오래됨) 차이는
그대로 적는다 — 차이를 숨기지 않는다.
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import re
import time
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

from policyuniverse.policy import Policy

import sys
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))

from iam_guard.actions import get_db, parse_pattern
from iam_guard.audit import audit_policy
from iam_guard.policy import load_text


def _version(pkg: str) -> str:
    try:
        return metadata.version(pkg)
    except metadata.PackageNotFoundError:  # pragma: no cover
        return "unknown"


def _raw_list(value) -> list:
    if value is None:
        return []
    return list(value) if isinstance(value, list) else [value]


def _load_corpus(corpus: Path):
    out = []
    for path in sorted(corpus.glob("*.json")):
        wrapper = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(wrapper, dict) and isinstance(wrapper.get("document"), dict):
            document = wrapper["document"]
        elif isinstance(wrapper, dict) and "Statement" in wrapper:
            document = wrapper
        else:
            document = None
        if isinstance(document, dict):
            out.append((path.name, document, wrapper if isinstance(wrapper, dict) else {}))
    return out


def crosscheck_policyuniverse(docs) -> dict:
    parsed = 0
    failed: list[str] = []
    stmt_total = 0
    stmt_agree = 0
    doc_fully_equal = 0
    field_agree = collections.Counter()
    field_total = collections.Counter()
    wildcard_patterns: set[str] = set()
    action_values_total = 0
    notresource_quirk = 0
    for name, document, _wrapper in docs:
        try:
            pol = Policy(document)
        except Exception:
            failed.append(name)
            continue
        parsed += 1
        text = json.dumps(document, ensure_ascii=False)
        doc = load_text(text, name=name)
        ours = doc.statements
        theirs = pol.statements
        field_total["statements_doc"] += 1
        if len(ours) == len(theirs):
            field_agree["statements_doc"] += 1
        all_equal = len(ours) == len(theirs)
        for i in range(min(len(ours), len(theirs))):
            stmt_total += 1
            o, t = ours[i], theirs[i]
            t_dict = t.statement if isinstance(t.statement, dict) else {}
            stmt_ok = True
            # effect
            field_total["effect"] += 1
            t_eff = str(t_dict.get("Effect", "")).strip().lower()
            o_eff = str(o.effect or "").strip().lower()
            if t_eff == o_eff:
                field_agree["effect"] += 1
            else:
                stmt_ok = False
            # action entries (raw strings, order-insensitive multiset)
            o_actions = sorted(a for a in o.action_values())
            t_actions = sorted(str(a) for a in _raw_list(t_dict.get("Action", t_dict.get("NotAction"))))
            field_total["actions"] += 1
            if o_actions == t_actions:
                field_agree["actions"] += 1
            else:
                stmt_ok = False
            action_values_total += len(o_actions)
            for a in o_actions:
                if "*" in a or "?" in a:
                    pat = parse_pattern(a)
                    if pat.valid and not pat.is_all:
                        wildcard_patterns.add(f"{pat.service}:{pat.action}".lower())
            # resource set — policyuniverse 의 .resources 는 NotResource 문장에서 {'*'} 를 돌려준다.
            # 같은 문서의 Statement 사전(Resource·NotResource)과 비교하고, 그 차이는 따로 센다.
            field_total["resources"] += 1
            o_res = sorted({r.strip() for r in o.resource_values()})
            if "NotResource" in t_dict and set(t.resources) == {"*"}:
                notresource_quirk += 1
            t_res = sorted({str(r) for r in _raw_list(t_dict.get("Resource", t_dict.get("NotResource")))})
            if o_res == t_res:
                field_agree["resources"] += 1
            else:
                stmt_ok = False
            # principal presence
            field_total["principal"] += 1
            o_has = bool(o.principals)
            t_has = bool(t.principals) or "Principal" in t_dict or "NotPrincipal" in t_dict
            if o_has == t_has:
                field_agree["principal"] += 1
            else:
                stmt_ok = False
            # condition presence
            field_total["condition"] += 1
            o_cond = o.condition_node is not None
            t_cond = "Condition" in t_dict
            if o_cond == t_cond:
                field_agree["condition"] += 1
            else:
                stmt_ok = False
            if stmt_ok:
                stmt_agree += 1
            else:
                all_equal = False
        if all_equal and len(ours) == len(theirs):
            doc_fully_equal += 1

    # 와일드카드 펼침 비교
    db = get_db()
    exp_same = 0
    exp_compared = 0
    exp_ours_only = 0
    exp_theirs_only = 0
    exp_theirs_subset = 0
    exp_diffs: list[dict] = []
    for pattern in sorted(wildcard_patterns):
        ours_set = {e.name.lower() for e in db.expand(*pattern.split(":", 1))}
        try:
            pol = Policy({"Version": "2012-10-17",
                          "Statement": [{"Effect": "Allow", "Action": [pattern], "Resource": "*"}]})
            theirs_set = {str(x).lower() for x in pol.statements[0].actions_expanded}
        except Exception:
            continue
        exp_compared += 1
        only_ours = ours_set - theirs_set
        only_theirs = theirs_set - ours_set
        exp_ours_only += len(only_ours)
        exp_theirs_only += len(only_theirs)
        if not only_ours and not only_theirs:
            exp_same += 1
        if not only_theirs:
            exp_theirs_subset += 1
        if (only_ours or only_theirs) and len(exp_diffs) < 12:
            exp_diffs.append({"pattern": pattern, "ours": len(ours_set), "theirs": len(theirs_set),
                              "ours_only": len(only_ours), "theirs_only": len(only_theirs),
                              "theirs_only_sample": sorted(only_theirs)[:5],
                              "ours_only_sample": sorted(only_ours)[:3]})

    return {
        "docs_attempted": len(docs),
        "docs_parsed": parsed,
        "docs_failed": failed[:20],
        "docs_failed_count": len(failed),
        "statements": {"ours": stmt_total, "compared": stmt_total,
                       "agree": stmt_agree, "rate": round(stmt_agree / max(1, stmt_total) * 100, 3)},
        "notresource_statements_where_policyuniverse_returns_star": notresource_quirk,
        "docs_fully_equal": doc_fully_equal,
        "docs_fully_equal_rate": round(doc_fully_equal / max(1, parsed) * 100, 3),
        "field_agree": {k: {"agree": field_agree[k], "total": field_total[k],
                            "rate": round(field_agree[k] / max(1, field_total[k]) * 100, 3)}
                        for k in ("statements_doc", "effect", "actions", "resources", "principal", "condition")},
        "action_values_compared": action_values_total,
        "wildcard_expansion": {
            "patterns": exp_compared, "identical": exp_same,
            "identical_rate": round(exp_same / max(1, exp_compared) * 100, 1),
            "ours_covers_theirs": exp_theirs_subset,
            "ours_only_actions": exp_ours_only, "theirs_only_actions": exp_theirs_only,
            "examples": exp_diffs,
        },
    }


def action_universe(docs) -> dict:
    ours = set(get_db().entries)
    # policyuniverse
    import policyuniverse

    data = json.loads(Path(policyuniverse.__file__).with_name("data.json").read_text(encoding="utf-8"))
    pu: set[str] = set()
    pu_services: set[str] = set()
    for _name, svc in data.items():
        prefix = (svc.get("prefix") or "").lower()
        if not prefix:
            continue
        pu_services.add(prefix)
        for action in (svc.get("actions") or {}):
            pu.add(f"{prefix}:{action}".lower())
    # parliament
    import parliament

    pdata = json.loads(Path(parliament.__file__).with_name("iam_definition.json").read_text(encoding="utf-8"))
    parl: set[str] = set()
    parl_services: set[str] = set()
    for svc in pdata:
        prefix = (svc.get("prefix") or "").lower()
        if not prefix:
            continue
        parl_services.add(prefix)
        for priv in svc.get("privileges") or []:
            if priv.get("privilege"):
                parl.add(f"{prefix}:{priv['privilege']}".lower())

    # 코퍼스에 실제로 나온 명시 액션
    corpus_actions: set[str] = set()
    for _name, document, _wrapper in docs:
        doc = load_text(json.dumps(document, ensure_ascii=False), name="x")
        for st in doc.statements:
            for raw, _line in st.actions:
                pat = parse_pattern(raw)
                if pat.valid and not pat.has_wildcard and not pat.is_all:
                    corpus_actions.add(f"{pat.service}:{pat.action}".lower())

    consensus = collections.Counter()
    ours_unknown_but_known_elsewhere: list[str] = []
    for action in corpus_actions:
        ko, kp, kl = action in ours, action in pu, action in parl
        consensus[(ko, kp, kl)] += 1
        if not ko and (kp or kl):
            ours_unknown_but_known_elsewhere.append(action)

    return {
        "ours": {"actions": len(ours), "services": len(get_db().services)},
        "policyuniverse": {"actions": len(pu), "services": len(pu_services)},
        "parliament": {"actions": len(parl), "services": len(parl_services)},
        "ours_vs_pu": {"both": len(ours & pu), "ours_only": len(ours - pu), "pu_only": len(pu - ours)},
        "ours_vs_parliament": {"both": len(ours & parl), "ours_only": len(ours - parl),
                               "parliament_only": len(parl - ours)},
        "corpus_explicit_actions": len(corpus_actions),
        "corpus_known_by_ours": sum(1 for a in corpus_actions if a in ours),
        "corpus_known_by_pu": sum(1 for a in corpus_actions if a in pu),
        "corpus_known_by_parliament": sum(1 for a in corpus_actions if a in parl),
        "consensus": {
            "all_three": consensus[(True, True, True)],
            "ours_only": consensus[(True, False, False)],
            "ours_and_pu_only": consensus[(True, True, False)],
            "ours_and_parliament_only": consensus[(True, False, True)],
            "pu_only": consensus[(False, True, False)],
            "parliament_only": consensus[(False, False, True)],
            "pu_and_parliament_only": consensus[(False, True, True)],
            "none": consensus[(False, False, False)],
        },
        "ours_unknown_but_known_elsewhere": len(ours_unknown_but_known_elsewhere),
        "ours_unknown_but_known_elsewhere_sample": sorted(ours_unknown_but_known_elsewhere)[:12],
        "none_sample": sorted(a for a in corpus_actions if a not in ours and a not in pu and a not in parl)[:12],
    }


def crosscheck_parliament(docs) -> dict:
    from parliament import analyze_policy_string

    issues = collections.Counter()
    docs_with_issue = collections.Counter()
    unknown_action_sets: dict[str, set[str]] = {}
    unknown_prefix_sets: dict[str, set[str]] = {}
    resource_star_docs_theirs: set[str] = set()
    failed: list[str] = []
    ours_unknown_actions: dict[str, set[str]] = {}
    ours_unknown_services: dict[str, set[str]] = {}
    ours_resource_star: set[str] = set()
    checked = 0
    for name, document, _wrapper in docs:
        doc = load_text(json.dumps(document, ensure_ascii=False), name=name)
        result = audit_policy(doc)
        my_unknown: set[str] = set()
        my_unknown_services: set[str] = set()
        for f in result.findings:
            if f.rule == "act-action-unknown":
                token = f.detail.split("'")[1].lower() if "'" in f.detail else ""
                if token:
                    my_unknown.add(token)
            elif f.rule == "act-service-unknown":
                service = f.detail.split("'")[1].lower() if "'" in f.detail else ""
                if service:
                    my_unknown_services.add(service)
            elif f.rule == "res-star-allow":
                ours_resource_star.add(name)
        if my_unknown_services:
            for st in doc.statements:
                for raw, _line in st.actions:
                    pat = parse_pattern(raw)
                    if pat.valid and not pat.is_all and pat.service in my_unknown_services:
                        my_unknown.add(f"{pat.service}:{pat.action}".lower())
        if my_unknown:
            ours_unknown_actions[name] = my_unknown
        if my_unknown_services:
            ours_unknown_services[name] = my_unknown_services
        try:
            report = analyze_policy_string(json.dumps(document, ensure_ascii=False))
        except Exception:
            failed.append(name)
            continue
        checked += 1
        their_unknown: set[str] = set()
        their_prefixes: set[str] = set()
        for finding in report.findings:
            issues[finding.issue] += 1
            docs_with_issue[finding.issue] += 1
            detail = str(finding.detail)
            if finding.issue == "UNKNOWN_ACTION":
                match = re.search(r"Unknown action (\S+)", detail)
                if match:
                    their_unknown.add(match.group(1).lower())
            elif finding.issue == "UNKNOWN_PREFIX":
                match = re.search(r"Unknown prefix (\S+)", detail)
                if match:
                    their_prefixes.add(match.group(1).lower())
            elif finding.issue == "RESOURCE_STAR":
                resource_star_docs_theirs.add(name)
        if their_unknown:
            unknown_action_sets[name] = their_unknown
        if their_prefixes:
            unknown_prefix_sets[name] = their_prefixes

    all_ours_unknown = set().union(*ours_unknown_actions.values()) if ours_unknown_actions else set()
    all_theirs_unknown = set().union(*unknown_action_sets.values()) if unknown_action_sets else set()
    all_ours_services = set().union(*ours_unknown_services.values()) if ours_unknown_services else set()
    all_theirs_prefixes = set().union(*unknown_prefix_sets.values()) if unknown_prefix_sets else set()
    docs_both_unknown = len(set(ours_unknown_actions) & set(unknown_action_sets))
    docs_both_star = len(ours_resource_star & resource_star_docs_theirs)

    return {
        "docs_checked": checked,
        "docs_failed": len(failed),
        "findings_total": sum(issues.values()),
        "by_issue": dict(issues.most_common()),
        "docs_with_issue": dict(docs_with_issue.most_common()),
        "unknown_actions": {
            "ours_docs": len(ours_unknown_actions),
            "theirs_docs": len(unknown_action_sets),
            "both_docs": docs_both_unknown,
            "ours_actions": len(all_ours_unknown),
            "theirs_actions": len(all_theirs_unknown),
            "both_actions": len(all_ours_unknown & all_theirs_unknown),
            "ours_only_sample": sorted(all_ours_unknown - all_theirs_unknown)[:10],
            "theirs_only_count": len(all_theirs_unknown - all_ours_unknown),
            "theirs_only_sample": sorted(all_theirs_unknown - all_ours_unknown)[:10],
        },
        "unknown_prefixes": {
            "ours_services": sorted(all_ours_services),
            "theirs_prefixes": sorted(all_theirs_prefixes),
            "both": sorted(all_ours_services & all_theirs_prefixes),
            "ours_only": sorted(all_ours_services - all_theirs_prefixes),
            "theirs_only": sorted(all_theirs_prefixes - all_ours_services),
        },
        "resource_star": {
            "ours_docs": len(ours_resource_star),
            "theirs_docs": len(resource_star_docs_theirs),
            "both_docs": docs_both_star,
            "ours_only": len(ours_resource_star - resource_star_docs_theirs),
            "theirs_only": len(resource_star_docs_theirs - ours_resource_star),
        },
    }


def crosscheck_dataset_flags(docs) -> dict:
    privesc = collections.Counter()
    unknown = collections.Counter()
    malformed = collections.Counter()
    cred = collections.Counter()
    for name, document, wrapper in docs:
        doc = load_text(json.dumps(document, ensure_ascii=False), name=name)
        result = audit_policy(doc)
        has_privesc = any(f.rule.startswith("risk-privesc") for f in result.findings)
        flag = wrapper.get("privesc") is True
        privesc["both" if (flag and has_privesc) else "dataset_only" if flag
                 else "ours_only" if has_privesc else "neither"] += 1
        my_unknown = any(f.rule in ("act-action-unknown", "act-service-unknown") for f in result.findings)
        theirs_unknown = bool(wrapper.get("unknown_actions"))
        unknown["both" if (my_unknown and theirs_unknown) else "dataset_only" if theirs_unknown
                else "ours_only" if my_unknown else "neither"] += 1
        my_parse = any(f.rule == "doc-json-invalid" for f in result.findings)
        their_malformed = wrapper.get("malformed") is True
        malformed["both" if (my_parse and their_malformed) else "dataset_only" if their_malformed
                  else "ours_only" if my_parse else "neither"] += 1
        my_cred = any(f.rule == "risk-sensitive-read-star" for f in result.findings)
        their_cred = wrapper.get("credentials_exposure") is True
        cred["both" if (my_cred and their_cred) else "dataset_only" if their_cred
             else "ours_only" if my_cred else "neither"] += 1
    return {"privesc": dict(privesc), "unknown_actions": dict(unknown),
            "malformed": dict(malformed), "credentials_exposure": dict(cred)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", required=True)
    parser.add_argument("--dataset", default="", help="iam-dataset 루트 (optional, 기록용)")
    parser.add_argument("--out", default="work/crosscheck.json")
    args = parser.parse_args(argv)
    docs = _load_corpus(Path(args.corpus))
    started = time.perf_counter()
    report = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "corpus_docs": len(docs),
        "versions": {
            "policyuniverse": _version("policyuniverse"),
            "parliament": _version("parliament"),
            "our_action_table": "2027-01-01 snapshot (iann0036/iam-dataset bcce966)",
        },
        "policyuniverse": crosscheck_policyuniverse(docs),
        "action_universe": action_universe(docs),
        "parliament": crosscheck_parliament(docs),
        "dataset_flags": crosscheck_dataset_flags(docs),
        "elapsed_seconds": round(time.perf_counter() - started, 2),
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{out} — policyuniverse 문장 일치 {report['policyuniverse']['statements']['rate']}% · "
          f"문서 통째 {report['policyuniverse']['docs_fully_equal_rate']}% · "
          f"펼침 동일 {report['policyuniverse']['wildcard_expansion']['identical_rate']}% · "
          f"{report['elapsed_seconds']}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
