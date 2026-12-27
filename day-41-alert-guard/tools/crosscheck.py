#!/usr/bin/env python3
"""독립 구현과 대조 — promtool(3.17.0) · amtool(0.35.1) · 실제 Alertmanager.

    python tools/crosscheck.py --corpus /tmp/alert-guard-corpus --promtool /path/promtool \\
        --amtool /path/amtool --alertmanager /path/alertmanager --report work/crosscheck.json

1. 규칙 파일: `promtool check rules` 의 통과/실패 ↔ 우리의 '구조적 막음'
2. 중복 규칙: `promtool check rules --lint=all --lint-fatal` 의 duplicate-rules ↔ 우리 `rule-duplicate-exact`
3. Alertmanager 설정: `amtool check-config` 의 통과/실패 ↔ 우리 am_route 막음
4. 라우팅: `amtool config routes test` 의 수신자 ↔ 우리 `match_routes` (같은 라우트 알고리즘인지)
5. 실제 Alertmanager: 알림을 POST 해 `/api/v2/alerts` 의 receivers·inhibitedBy·silencedBy ↔ 우리 simulate
   (examples/after 의 설정·알림, 그리고 NodeDown 침묵을 추가해 '침묵된 source 도 억제하는지')
"""

from __future__ import annotations

import argparse
import json
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from alert_guard import alertmanager as AM  # noqa: E402
from alert_guard import audit as A  # noqa: E402
from alert_guard import model as M  # noqa: E402
from alert_guard.rule_defs import BLOCK, RULES  # noqa: E402

STRUCTURAL = {"bundle", "group", "rule", "expr", "template", "record"}
NON_STRUCTURAL_BLOCKS = {"rule-duplicate-exact", "record-cycle"}
POLICY_RULES = ("scrape_interval", "evaluation_interval")


def run(cmd: list[str], timeout: int = 30) -> tuple[int, str]:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def load_rules_bundle(path: Path) -> tuple[M.Bundle, A.AuditResult]:
    bundle = M.Bundle()
    M.set_policy(bundle, scrape_interval="15s", evaluation_interval="1m")
    M.add_rules_file(bundle, path)
    return bundle, A.audit_bundle(bundle)


def load_am_bundle(path: Path) -> tuple[M.Bundle, A.AuditResult]:
    bundle = M.Bundle()
    M.set_policy(bundle, scrape_interval="15s", evaluation_interval="1m")
    M.set_policy(bundle, now=1798243200.0)
    M.add_alertmanager_file(bundle, path)
    return bundle, A.audit_bundle(bundle)


def structural_blocks(result: A.AuditResult) -> list[str]:
    out = []
    for f in result.findings:
        if f.severity != BLOCK:
            continue
        if RULES[f.rule].area not in STRUCTURAL:
            continue
        if f.rule in NON_STRUCTURAL_BLOCKS:
            continue
        out.append(f.rule)
    return sorted(set(out))


def am_blocks(result: A.AuditResult) -> list[str]:
    out = []
    for f in result.findings:
        if f.severity != BLOCK:
            continue
        if RULES[f.rule].area != "am_route":
            continue
        if f.rule.startswith("policy-"):
            continue
        if f.rule in ("am-url-secret", "am-webhook-url-insecure"):
            continue   # 보안 권고는 amtool check-config 가 보지 않는다 — 구조 검증만 대조한다
        out.append(f.rule)
    return sorted(set(out))


# --------------------------------------------------------------------------- 라우팅 대조

def sample_from_regex(pattern: str) -> str | None:
    candidates = []
    for part in pattern.split("|"):
        token = part.strip()
        token = token.removeprefix("^").removesuffix("$")
        token = token.replace(".*", "x").replace(".+", "x").replace("\\d+", "1").replace("\\d", "1")
        token = token.replace("[0-9]+", "1").replace("[a-z]+", "a").replace("..", "xx")
        token = token.replace("\\-", "-").replace("\\.", ".")
        if "\\" in token or "(" in token or "[" in token or "?" in token or "*" in token or "+" in token:
            continue
        candidates.append(token)
    for token in candidates:
        try:
            if re.fullmatch(pattern, token):
                return token
        except re.error:
            continue
    return None


def candidate_label_sets(cfg: AM.AMConfig, limit: int = 12) -> list[dict[str, str]]:
    values: dict[str, list[str]] = {}
    for route in cfg.route.walk():
        for m in route.matchers:
            if m.error:
                continue
            bucket = values.setdefault(m.name, [])
            if m.op == "=" and m.value not in bucket:
                bucket.append(m.value)
            elif m.op == "=~":
                sample = sample_from_regex(m.value)
                if sample and sample not in bucket:
                    bucket.append(sample)
            elif m.op == "!=" and m.value not in bucket:
                bucket.append(m.value)
    names = list(values.items())[:4]
    combos: list[dict[str, str]] = [{"alertname": "TestAlert"}]
    for name, vals in names:
        options = list(dict.fromkeys(vals + ["__nomatch__"]))[:3]
        next_combos: list[dict[str, str]] = []
        for base in combos:
            for value in options:
                item = dict(base)
                item[name] = value
                next_combos.append(item)
        combos = next_combos[:limit]
    return combos[:limit]


def amtool_routes_test(amtool: str, path: Path, labels: dict[str, str]) -> tuple[bool, list[str]]:
    cmd = [amtool, "config", "routes", "test", f"--config.file={path}"] + [
        f"{k}={v}" for k, v in labels.items()]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    out = proc.stdout or ""
    receivers: list[str] = []
    for line in out.splitlines():
        line = line.strip()
        if not line or line.startswith("WARNING") or " level=" in line or " msg=" in line:
            continue
        for name in line.split(","):
            name = name.strip()
            if name and name not in receivers:
                receivers.append(name)
    return proc.returncode == 0, receivers


def route_compare(amtool: str, corpus: Path, manifest: dict) -> dict:
    cases = 0
    agree = 0
    mismatches: list[dict] = []
    configs = 0
    for entry in manifest.get("alertmanager", []):
        path = corpus / "am" / entry["file"]
        if not path.exists():
            continue
        rc_cfg, out_cfg = run([amtool, "check-config", str(path)])
        if rc_cfg != 0:
            continue
        bundle, result = load_am_bundle(path)
        cfg = bundle.alertmanager
        if cfg is None or cfg.route is None:
            continue
        if any(m.error for r in cfg.route.walk() for m in r.matchers):
            continue
        configs += 1
        for labels in candidate_label_sets(cfg):
            ok, expected = amtool_routes_test(amtool, path, labels)
            if not ok:
                continue
            paths = AM.match_routes(cfg.route, labels)
            actual = sorted({r.receiver for r in paths if r.receiver})
            cases += 1
            if sorted(expected) == actual:
                agree += 1
            elif len(mismatches) < 30:
                mismatches.append({"repo": entry["repo"], "path": entry["path"], "labels": labels,
                                   "amtool": sorted(expected), "ours": actual})
    return {"configs": configs, "cases": cases, "agree": agree,
            "agreement": round(agree / cases, 4) if cases else None, "mismatches": mismatches}


# --------------------------------------------------------------------------- 실제 Alertmanager

def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _http(url: str, method: str = "GET", payload: object | None = None, timeout: float = 5.0):
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"} if data else {})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read().decode()
        if not body.strip():
            return None
        try:
            return json.loads(body)
        except json.JSONDecodeError:
            return body


def runtime_compare(alertmanager_bin: str) -> dict:
    examples = ROOT / "examples" / "after"
    bundle = M.Bundle()
    M.load_bundle_dir(bundle, examples)
    cfg = bundle.alertmanager
    assert cfg is not None and cfg.route is not None

    port = _free_port()
    with tempfile.TemporaryDirectory() as tmp:
        log = open(Path(tmp) / "am.log", "w")
        proc = subprocess.Popen(
            [alertmanager_bin, f"--config.file={examples / 'alertmanager.yml'}",
             f"--storage.path={tmp}/data", f"--web.listen-address=127.0.0.1:{port}",
             "--cluster.listen-address="],
            stdout=log, stderr=subprocess.STDOUT)
        base = f"http://127.0.0.1:{port}"
        try:
            for _ in range(60):
                try:
                    _http(f"{base}/-/healthy", timeout=1.0)
                    break
                except Exception:  # noqa: BLE001
                    time.sleep(0.25)
            else:
                return {"ok": False, "error": "Alertmanager 가 뜨지 않았다"}
            now = datetime.now(timezone.utc).replace(microsecond=0)
            starts = now.strftime("%Y-%m-%dT%H:%M:%SZ")
            payload = [{"labels": a.labels, "startsAt": starts} for a in bundle.alerts if a.error is None]
            _http(f"{base}/api/v2/alerts", "POST", payload)
            time.sleep(1.5)
            got = _http(f"{base}/api/v2/alerts?active=true&silenced=true&inhibited=true")
            runtime = {}
            for a in got:
                name = a["labels"]["alertname"]
                runtime[name] = {
                    "receivers": sorted(r["name"] for r in a.get("receivers", [])),
                    "state": a["status"]["state"],
                    "inhibitedBy": len(a["status"].get("inhibitedBy", [])),
                    "silencedBy": len(a["status"].get("silencedBy", [])),
                }
            ours = AM.simulate(cfg, bundle.alerts, bundle.silences, now.timestamp())
            ours_map = {}
            for res in ours:
                if res.alert.error is not None:
                    continue
                ours_map[res.alert.alertname] = {
                    "receivers": sorted(res.receivers),
                    "inhibited": len(res.inhibited_by),
                    "silenced": len(res.silenced_by),
                }
            agree = 0
            rows = []
            for name, rt in sorted(runtime.items()):
                mine = ours_map.get(name, {})
                ok = (rt["receivers"] == mine.get("receivers")
                      and (rt["inhibitedBy"] > 0) == (mine.get("inhibited", 0) > 0)
                      and (rt["silencedBy"] > 0) == (mine.get("silenced", 0) > 0))
                agree += int(ok)
                rows.append({"alertname": name, "runtime": rt, "ours": mine, "agree": ok})

            # 침묵을 하나 넣고: 침묵된 source(NodeDown)가 여전히 target(HostDiskFull)을 억제하는지
            end = datetime.fromtimestamp(now.timestamp() + 3600, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            sid = _http(f"{base}/api/v2/silences", "POST", {
                "matchers": [{"name": "alertname", "value": "NodeDown", "isRegex": False, "isEqual": True}],
                "startsAt": starts, "endsAt": end, "createdBy": "alert-guard-crosscheck",
                "comment": "silenced source still inhibits?"})
            time.sleep(1.0)
            got2 = _http(f"{base}/api/v2/alerts?active=true&silenced=true&inhibited=true")
            after_silence = {}
            for a in got2:
                name = a["labels"]["alertname"]
                after_silence[name] = {"silencedBy": len(a["status"].get("silencedBy", [])),
                                       "inhibitedBy": len(a["status"].get("inhibitedBy", []))}
            silence_check = {
                "silence_id": (sid or {}).get("silenceID"),
                "node_down_silenced": after_silence.get("NodeDown", {}).get("silencedBy", 0) > 0,
                "host_disk_still_inhibited": after_silence.get("HostDiskFull", {}).get("inhibitedBy", 0) > 0,
            }
            return {"ok": True, "alerts": rows, "agree": agree, "total": len(rows),
                    "all_agree": agree == len(rows) and len(rows) > 0, "silence_check": silence_check}
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            log.close()


# --------------------------------------------------------------------------- 본문

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", default="/tmp/alert-guard-corpus")
    parser.add_argument("--promtool", default="promtool")
    parser.add_argument("--amtool", default="amtool")
    parser.add_argument("--alertmanager", default="")
    parser.add_argument("--report", default=str(ROOT / "work" / "crosscheck.json"))
    parser.add_argument("--max-route-combos", type=int, default=12)
    args = parser.parse_args(argv)

    corpus = Path(args.corpus)
    manifest = json.loads((corpus / "manifest.json").read_text(encoding="utf-8"))

    # 1·2 규칙 파일
    rule_rows: list[dict] = []
    prom_time: list[float] = []
    for entry in manifest.get("rules", []):
        path = corpus / "rules" / entry["file"]
        if not path.exists():
            continue
        rc, out = run([args.promtool, "check", "rules", str(path)])
        rc_lint, out_lint = run([args.promtool, "check", "rules", "--lint=all", "--lint-fatal", str(path)])
        _bundle, result = load_rules_bundle(path)
        mine = structural_blocks(result)
        my_valid = not mine
        prom_valid = rc == 0
        dup_applicable = prom_valid   # promtool 은 파일이 파싱될 때만 duplicate-rules lint 를 돌린다
        dup_prom = "duplicate rule" in out_lint
        dup_ours = "rule-duplicate-exact" in result.rules_hit
        rule_rows.append({
            "repo": entry["repo"], "path": entry["path"], "promtool_rc": rc, "promtool_valid": prom_valid,
            "ours_valid": my_valid, "ours_blocks": mine, "agree": prom_valid == my_valid,
            "promtool_lint_dup": dup_prom, "ours_dup": dup_ours,
            "dup_applicable": dup_applicable,
            "dup_agree": (dup_prom == dup_ours) if dup_applicable else True,
            "promtool_says": " ".join(out.splitlines()[1:4])[:300] if rc != 0 else "",
        })
    rule_total = len(rule_rows)
    rule_agree = sum(1 for r in rule_rows if r["agree"])
    dup_applicable = sum(1 for r in rule_rows if r["dup_applicable"])
    dup_agree = sum(1 for r in rule_rows if r["dup_applicable"] and r["dup_agree"])
    rule_disagree = [r for r in rule_rows if not r["agree"]]
    dup_disagree = [r for r in rule_rows if not r["dup_agree"]]

    # 3 Alertmanager 설정 구조
    am_rows: list[dict] = []
    for entry in manifest.get("alertmanager", []):
        path = corpus / "am" / entry["file"]
        if not path.exists():
            continue
        rc, out = run([args.amtool, "check-config", str(path)])
        _bundle, result = load_am_bundle(path)
        mine = am_blocks(result)
        prom_valid = rc == 0
        my_valid = not mine
        am_rows.append({
            "repo": entry["repo"], "path": entry["path"], "amtool_rc": rc, "amtool_valid": prom_valid,
            "ours_valid": my_valid, "ours_blocks": mine, "agree": prom_valid == my_valid,
            "amtool_says": " ".join(out.splitlines()[:3])[:300] if rc != 0 else "",
        })
    am_total = len(am_rows)
    am_agree = sum(1 for r in am_rows if r["agree"])
    am_disagree = [r for r in am_rows if not r["agree"]]

    # 4 라우팅
    routing = route_compare(args.amtool, corpus, manifest)

    # 5 실제 Alertmanager
    runtime = runtime_compare(args.alertmanager) if args.alertmanager else {"skipped": "alertmanager 바이너리 없음"}

    report = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "versions": {
            "promtool": run([args.promtool, "--version"])[1].splitlines()[0] if rule_total else None,
            "amtool": run([args.amtool, "--version"])[1].splitlines()[0],
        },
        "rules": {
            "files": rule_total, "agree": rule_agree,
            "agreement": round(rule_agree / rule_total, 4) if rule_total else None,
            "disagreements": rule_disagree,
            "duplicate_lint": {"agree": dup_agree, "total": dup_applicable,
                               "disagreements": dup_disagree[:20]},
        },
        "alertmanager_config": {
            "files": am_total, "agree": am_agree,
            "agreement": round(am_agree / am_total, 4) if am_total else None,
            "disagreements": am_disagree,
        },
        "routing": routing,
        "runtime_alertmanager": runtime,
    }
    out = Path(args.report)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"규칙 파일 {rule_total}개 — promtool↔우리 통과/실패 일치 {rule_agree}/{rule_total}")
    for d in rule_disagree[:10]:
        print(f"  불일치 {d['repo']}/{d['path']}: promtool {d['promtool_valid']} · 우리 {d['ours_valid']} {d['ours_blocks']} · {d['promtool_says'][:120]}")
    print(f"중복 lint 일치 {dup_agree}/{dup_applicable} (파싱 성공 파일만)")
    print(f"Alertmanager {am_total}개 — amtool↔우리 일치 {am_agree}/{am_total}")
    for d in am_disagree[:10]:
        print(f"  불일치 {d['repo']}/{d['path']}: amtool {d['amtool_valid']} · 우리 {d['ours_valid']} {d['ours_blocks']} · {d['amtool_says'][:120]}")
    print(f"라우팅 {routing['configs']}개 설정 · {routing['cases']}조합 일치 {routing['agree']} ({routing['agreement']})")
    for m in routing["mismatches"][:10]:
        print(f"  불일치 {m['repo']}/{m['path']} {m['labels']}: amtool {m['amtool']} · 우리 {m['ours']}")
    if runtime.get("ok"):
        print(f"실제 Alertmanager — {runtime['agree']}/{runtime['total']} 알림 일치 · 침묵된 source 억제 {runtime['silence_check']}")
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
