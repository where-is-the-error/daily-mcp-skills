"""CLI — `alert-guard check <폴더|파일>` · `expr` · `route` · `fix` · `catalog` · `explain` · `overview`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import alertmanager as AM
from . import audit as audit_mod
from . import fix as fix_mod
from . import model as M
from . import report as report_mod
from .rule_defs import AREA_ORDER, RULES

TOOL_COUNT = 24


def _looks_like_am(text: str) -> bool:
    lowered = "\n" + text
    return ("\nroute:" in lowered and ("receivers:" in text or "inhibit_rules:" in text)
            and "\ngroups:" not in lowered)


def load_path(path: str, *, scrape: str | None = None, evaluation: str | None = None,
              now_text: str | None = None) -> M.Bundle:
    p = Path(path).expanduser().resolve()
    bundle = M.Bundle()
    if scrape:
        M.set_policy(bundle, scrape_interval=scrape)
    if evaluation:
        M.set_policy(bundle, evaluation_interval=evaluation)
    if now_text:
        M.set_policy(bundle, now_text=now_text)
    if not p.exists():
        raise SystemExit(f"없는 경로입니다: {p}")
    if p.is_dir():
        M.load_bundle_dir(bundle, p)
        return bundle
    name = p.name.lower()
    if name in ("alerts.yaml", "alerts.yml", "alerts.json"):
        M.add_alerts_file(bundle, p)
        return bundle
    if name in ("silences.yaml", "silences.yml", "silences.json"):
        M.add_silences_file(bundle, p)
        return bundle
    if name in ("policy.yaml", "policy.yml", "policy.json"):
        M.load_policy_file(bundle, p)
        return bundle
    text, error = M._text(p)
    if name.startswith("alertmanager") or (text and _looks_like_am(text)):
        M.add_alertmanager_text(bundle, text, p.name, text_error=error)
    else:
        M.add_rules_file(bundle, p)
    return bundle


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="alert-guard",
                                     description="Prometheus 규칙·Alertmanager 설정을 붙이기 전에 읽고 잰다")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="묶음(폴더 또는 파일)을 읽어 점수·판정·걸린 규칙")
    check.add_argument("path", help="폴더(규칙 YAML·alertmanager.yml·alerts.yaml·silences.yaml·policy.yaml) 또는 파일 하나")
    check.add_argument("--json", action="store_true")
    check.add_argument("--limit", type=int, default=20)
    check.add_argument("--grouped", action="store_true")
    check.add_argument("--rules", action="store_true", help="규칙 목록")
    check.add_argument("--routes", action="store_true", help="Alertmanager 라우트 트리·수신자·억제 규칙")
    check.add_argument("--simulate", action="store_true", help="알림 라우팅·억제·침묵 시뮬레이션")
    check.add_argument("--expr", help="이 PromQL 식을 따로 읽어 요약 (그리고 감사에 넣지 않음)")
    check.add_argument("--plan", action="store_true", help="고치기 계획(자동/사람)")
    check.add_argument("--verification", action="store_true", help="검증 계획")
    check.add_argument("--scrape", help="scrape_interval (예: 15s)")
    check.add_argument("--eval", dest="evaluation", help="evaluation_interval (예: 30s)")
    check.add_argument("--now", help="침묵 판정 기준 시각 (RFC3339)")

    expr = sub.add_parser("expr", help="PromQL 식 하나를 읽고 요약 (평가하지 않음)")
    expr.add_argument("expr")
    expr.add_argument("--scrape", help="scrape_interval (창 배수 계산)")
    expr.add_argument("--json", action="store_true")

    route = sub.add_parser("route", help="Alertmanager 설정에 라벨 하나를 넣고 어디로 가는지 계산")
    route.add_argument("config", help="alertmanager.yml")
    route.add_argument("--label", action="append", default=[], help="k=v (여러 번)")
    route.add_argument("--alerts", help="alerts.yaml (침묵·억제 확인용, 선택)")
    route.add_argument("--silences", help="silences.yaml (선택)")
    route.add_argument("--now", help="기준 시각 RFC3339")

    fix = sub.add_parser("fix", help="자동 수정본을 새 파일에 쓰고 다시 잰다 (원본 불변)")
    fix.add_argument("path", help="규칙 YAML 또는 alertmanager.yml")
    fix.add_argument("--out", required=True, help="새로 쓸 .yml 경로")
    fix.add_argument("--scrape")
    fix.add_argument("--eval", dest="evaluation")

    catalog = sub.add_parser("catalog", help="규칙 목록")
    catalog.add_argument("--area")
    catalog.add_argument("--json", action="store_true")

    explain = sub.add_parser("explain", help="규칙 하나 설명")
    explain.add_argument("rule")

    sub.add_parser("overview", help="이 도구가 무엇을 하고 무엇을 하지 않는지")
    return parser


def _exit_code(result: audit_mod.AuditResult) -> int:
    return {"pass": 0, "warn": 1, "hold": 2}[result.verdict]


def _labels_from_args(items: list[str]) -> dict[str, str]:
    labels: dict[str, str] = {}
    for item in items:
        if "=" not in item:
            raise SystemExit(f"--label 은 k=v 형식입니다: {item}")
        key, value = item.split("=", 1)
        labels[key.strip()] = value
    return labels


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "catalog":
        if args.area and args.area not in AREA_ORDER:
            raise SystemExit(f"그런 영역이 없습니다: {args.area} — {', '.join(AREA_ORDER)}")
        if args.json:
            items = [r.as_dict() for r in RULES.values() if not args.area or r.area == args.area]
            print(json.dumps(items, ensure_ascii=False, indent=2))
        else:
            print(report_mod.catalog_text(args.area))
        return 0
    if args.command == "explain":
        if args.rule not in RULES:
            raise SystemExit(f"그런 규칙이 없습니다: {args.rule}")
        print(report_mod.explain_text(args.rule))
        return 0
    if args.command == "overview":
        print(report_mod.overview_text(TOOL_COUNT))
        return 0
    if args.command == "expr":
        if args.json:
            print(report_mod.json_dumps(report_mod.expr_summary(args.expr)))
        else:
            scrape = None
            if args.scrape:
                try:
                    from .duration import parse_duration
                    scrape = parse_duration(args.scrape)
                except ValueError as exc:
                    raise SystemExit(f"--scrape: {exc}")
            print(report_mod.expr_report_text(args.expr, scrape))
        return 0
    if args.command == "route":
        bundle = load_path(args.config, now_text=args.now)
        if args.alerts:
            M.add_alerts_file(bundle, Path(args.alerts).expanduser().resolve())
        if args.silences:
            M.add_silences_file(bundle, Path(args.silences).expanduser().resolve())
        labels = _labels_from_args(args.label)
        if not labels:
            raise SystemExit("--label alertname=… 처럼 라벨을 하나 이상 주세요")
        labels.setdefault("alertname", labels.get("alertname", "TestAlert"))
        print(report_mod.route_simulate_text(bundle, labels))
        return 0
    if args.command == "fix":
        path = Path(args.path).expanduser().resolve()
        if not path.is_file():
            raise SystemExit(f"없는 파일입니다: {path}")
        bundle = load_path(str(path), scrape=args.scrape, evaluation=args.evaluation)
        before = audit_mod.audit_bundle(bundle)
        try:
            if bundle.alertmanager is not None and (path.name.lower().startswith("alertmanager") or bundle.alertmanager.route is not None):
                outcome = fix_mod.apply_alertmanager_fix(bundle, args.out, before)
            else:
                if not bundle.rule_files:
                    raise SystemExit("고칠 규칙 파일을 읽지 못했습니다")
                outcome = fix_mod.apply_rules_fix(bundle, bundle.rule_files[0], args.out, before)
        except (FileExistsError, ValueError) as exc:
            print(f"오류: {exc}", file=sys.stderr)
            return 1
        print(f"새 파일: {outcome.path}")
        print(f"자동 수정 {len(outcome.changes)}개" + (":" if outcome.changes else ""))
        for change in outcome.changes:
            print(f"  - {change}")
        if outcome.skipped:
            print("건너뜀(사람 몫): " + "; ".join(outcome.skipped[:6]))
        if outcome.before and outcome.after:
            print(report_mod.compare_text(outcome.before, outcome.after))
            if outcome.after.findings:
                print("\n".join(report_mod.finding_lines(outcome.after, limit=12)))
        return _exit_code(outcome.after) if outcome.after else 0

    bundle = load_path(args.path, scrape=args.scrape, evaluation=args.evaluation, now_text=args.now)
    if not bundle.has_anything():
        raise SystemExit(f"읽을 규칙·설정이 없습니다: {args.path}")
    result = audit_mod.audit_bundle(bundle)
    if args.command == "check":
        if args.json:
            payload = result.as_dict()
            payload["summary"] = bundle.summary()
            payload["policy"] = bundle.policy.to_dict()
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(report_mod.audit_text(bundle, result, limit=args.limit, grouped=args.grouped))
            if args.rules:
                print()
                print(report_mod.rules_report_text(bundle))
                print()
                print(report_mod.alertmanager_report_text(bundle.alertmanager) if bundle.alertmanager else "Alertmanager 설정 없음")
            if args.routes:
                if bundle.alertmanager:
                    print("\n" + report_mod.alertmanager_report_text(bundle.alertmanager))
                else:
                    print("\nAlertmanager 설정이 없습니다")
            if args.simulate:
                print("\n" + report_mod.simulation_text(bundle))
            if args.expr:
                print("\n" + report_mod.expr_report_text(args.expr, bundle.policy.scrape_interval_s))
            if args.plan:
                print("\n" + report_mod.harden_plan_text(fix_mod.harden_plan(result)))
            if args.verification:
                print("\n" + report_mod.verification_text(fix_mod.verification_plan(bundle)))
        return _exit_code(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
