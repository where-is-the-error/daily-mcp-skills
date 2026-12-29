#!/usr/bin/env python3
"""공개 .proto 코퍼스 실측 — 내려받은 원문은 저장소에 넣지 않고 수치만 남긴다.

    python3 tools/corpus_probe.py --corpus /workspace/.tmp-day43/corpus --out work/corpus-report.json

읽는 것: googleapis(일부 디렉터리 + google/cloud 표본) · protocolbuffers/protobuf ·
grpc/grpc-proto · open-telemetry/opentelemetry-proto · prometheus/client_model.
스냅샷 두 벌의 실제 diff 도 함께 잰다 (opentelemetry-proto · client_model · protobuf).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from proto_guard.bundle import Bundle, build  # noqa: E402
from proto_guard.diff import diff_bundle  # noqa: E402
from proto_guard.errors import ParseError  # noqa: E402
from proto_guard.lint import lint_bundle  # noqa: E402
from proto_guard.model import build_model  # noqa: E402
from proto_guard.parser import parse  # noqa: E402
from proto_guard.rule_defs import AREA_ORDER, RULES  # noqa: E402


def _proto_files(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    return sorted(p for p in root.rglob("*.proto"))


IMPORT_RE = re.compile(r'^\s*import\s+(?:public\s+|weak\s+|option\s+)?"([^"]+)"', re.M)


def collect(corpus: Path, cloud_sample: int = 220) -> list[dict]:
    """(파일, 묶음 키, import 를 찾을 include 폴더들) 목록 — import 의존도를 따라 닫힌 집합으로 모은다."""
    items: list[dict] = []
    keys: set[str] = set()

    def add_one(path: Path, base: Path, group: str, includes: list[Path]) -> bool:
        key = path.relative_to(base).as_posix()
        if key in keys:
            return False
        keys.add(key)
        items.append({"group": group, "abs": path, "key": key,
                      "includes": [str(x) for x in includes]})
        return True

    def closure(seeds: list[Path], group: str, base: Path, includes: list[Path]) -> None:
        queue = list(seeds)
        for p in seeds:
            add_one(p, base, group, includes)
        while queue:
            p = queue.pop()
            try:
                text = p.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            for imp in IMPORT_RE.findall(text):
                cand = base / imp
                if cand.is_file():
                    if add_one(cand, base, group, includes):
                        queue.append(cand)
                    continue
                for inc in includes:
                    if inc == base:
                        continue
                    other = inc / imp
                    if other.is_file():
                        if add_one(other, inc, group if inc == base else "dep:" + inc.name, [inc, base]):
                            queue.append(other)
                        break

    pb_src = corpus / "protobuf" / "src"
    pb = corpus / "protobuf"
    g = corpus / "googleapis"
    if g.is_dir():
        includes = [g, pb_src]
        dirs = ["google/api", "google/rpc", "google/type", "google/longrunning", "google/iam",
                "google/logging", "google/pubsub", "google/spanner", "google/firestore", "google/storage"]
        files: list[Path] = []
        for d in dirs:
            files.extend(_proto_files(g / d))
        cloud = _proto_files(g / "google" / "cloud")
        files.extend(cloud[:cloud_sample])
        closure(files, "googleapis", g, includes)

    if pb.is_dir():
        closure(_proto_files(pb_src), "protobuf-src", pb_src, [pb_src, pb])
        closure(_proto_files(pb / "examples"), "protobuf-examples", pb, [pb, pb_src])

    for name in ("grpc-proto", "opentelemetry-proto", "client_model"):
        d = corpus / name
        if d.is_dir():
            closure(_proto_files(d), name, d, [d, pb_src])
    return items


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return None


def build_bundle(items: list[dict], baseline_items: list[dict] | None = None) -> Bundle:
    b = Bundle()
    for it in items:
        if it["key"] in b.sources:
            continue
        text = _read_text(it["abs"])
        if text is not None:
            b.sources[it["key"]] = text
    for it in baseline_items or []:
        if it["key"] in b.baseline_sources:
            continue
        text = _read_text(it["abs"])
        if text is not None:
            b.baseline_sources[it["key"]] = text
    build(b)
    return b


def model_stats(model) -> dict:
    msgs = list(model.messages.values())
    enums = list(model.enums.values())
    svcs = list(model.services.values())
    return {
        "files": len(model.files),
        "messages": len(msgs),
        "fields": sum(len(m.fields) for m in msgs),
        "oneofs": sum(len(m.oneofs) for m in msgs),
        "enums": len(enums),
        "enum_values": sum(len(e.values) for e in enums),
        "services": len(svcs),
        "methods": sum(len(s.methods) for s in svcs),
    }


def _snapshot_items(base: Path, style: str) -> list[dict]:
    items: list[dict] = []
    if style == "src":
        src = base / "src"
        for p in _proto_files(src):
            items.append({"abs": p, "key": p.relative_to(src).as_posix()})
        for p in _proto_files(base / "examples"):
            items.append({"abs": p, "key": p.relative_to(base).as_posix()})
    elif style == "src-top":
        src = base / "src"
        top = src / "google" / "protobuf"
        for p in sorted(top.glob("*.proto")):
            items.append({"abs": p, "key": p.relative_to(src).as_posix()})
    else:
        for p in _proto_files(base):
            items.append({"abs": p, "key": p.relative_to(base).as_posix()})
    return items


def snapshot_diffs(snaps: Path) -> list[dict]:
    pairs = [
        ("opentelemetry-proto v1.4.0 → v1.8.0", "otel-1.4.0", "otel-1.8.0", "root"),
        ("prometheus/client_model v0.6.1 → v0.6.3", "prom-0.6.1", "prom-0.6.3", "root"),
        ("protocolbuffers/protobuf v25.0 → v29.0 (src 전체)", "pb-v25.0", "pb-v29.0", "src"),
        ("protocolbuffers/protobuf v25.0 → v29.0 (google/protobuf 최상위)", "pb-v25.0", "pb-v29.0", "src-top"),
    ]
    out: list[dict] = []
    for label, old, new, style in pairs:
        old_dir, new_dir = snaps / old, snaps / new
        if not old_dir.is_dir() or not new_dir.is_dir():
            continue
        base_items = _snapshot_items(old_dir, style)
        cur_items = _snapshot_items(new_dir, style)
        # 현재 쪽에만 있는 새 파일도 비교 대상이 되도록 합친다 (기준선 키는 그대로)
        all_cur = list(cur_items)
        keys = {i["key"] for i in all_cur}
        for it in base_items:
            if it["key"] not in keys:
                all_cur.append(it)
        base_keys = {i["key"] for i in base_items}
        base_only = [i for i in base_items if i["key"] in base_keys]
        bundle = build_bundle(all_cur, base_only)
        res = diff_bundle(bundle)
        rules = Counter(f.rule for f in res.findings)
        out.append({
            "pair": label,
            "baseline_files": len(base_items),
            "current_files": len(cur_items),
            "breaking": res.breaking,
            "dangerous": res.dangerous,
            "compatible": res.compatible,
            "hold": res.hold,
            "top_rules": [{"rule": r, "count": n, "severity": RULES[r].severity}
                          for r, n in rules.most_common(10)],
            "samples": [{"rule": f.rule, "message": f.message} for f in res.findings[:6]],
        })
    return out


def probe(corpus: Path, cloud_sample: int = 220, top: int = 20) -> dict:
    items = collect(corpus, cloud_sample)
    t0 = time.perf_counter()
    parse_failures: list[dict] = []
    parsed_ok = 0
    for it in items:
        text = _read_text(it["abs"])
        if text is None:
            continue
        try:
            parse(text, it["key"])
            parsed_ok += 1
        except ParseError as exc:
            parse_failures.append({"file": it["key"], "line": exc.line, "message": exc.message})
    parse_ms = (time.perf_counter() - t0) * 1000

    bundle = build_bundle(items)
    t1 = time.perf_counter()
    findings = lint_bundle(bundle)
    lint_ms = (time.perf_counter() - t1) * 1000

    sev = Counter(f.severity for f in findings)
    rules = Counter(f.rule for f in findings)
    area_counts = {}
    for area in AREA_ORDER:
        c = Counter(f.severity for f in findings if RULES[f.rule].area == area)
        area_counts[area] = {k: c.get(k, 0) for k in ("block", "warn", "note", "hold")}
    groups = Counter(it["group"] for it in items)
    verdicts = Counter()
    for f in findings:
        pass
    # 묶음 파일별 판정 분포 (파일 하나에 걸린 심각도 최고치)
    per_file: dict[str, set[str]] = {}
    for f in findings:
        if f.file:
            per_file.setdefault(f.file, set()).add(f.severity)
    for file, sevs in per_file.items():
        if "block" in sevs:
            verdicts["보류(막음)"] += 1
        elif "hold" in sevs:
            verdicts["보류(확인)"] += 1
        elif "warn" in sevs:
            verdicts["주의"] += 1
        else:
            verdicts["참고만"] += 1
    for it in items:
        if it["key"] in bundle.model.files and it["key"] not in per_file:
            verdicts["통과"] += 1

    stats = model_stats(bundle.model)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "corpus_dir": str(corpus),
        "files_collected": len(items),
        "groups": dict(groups),
        "parse_ok": parsed_ok,
        "parse_failures": len(parse_failures),
        "parse_failure_samples": parse_failures[:12],
        "parse_ms_total": round(parse_ms, 1),
        "parse_ms_per_file": round(parse_ms / max(1, len(items)), 3),
        "model": stats,
        "lint_ms_total": round(lint_ms, 1),
        "lint_ms_per_file": round(lint_ms / max(1, len(items)), 3),
        "severity": {k: sev.get(k, 0) for k in ("block", "warn", "note", "hold")},
        "area_counts": area_counts,
        "rules_hit": len(rules),
        "top_rules": [{"rule": r, "count": n, "severity": RULES[r].severity, "area": RULES[r].area}
                      for r, n in rules.most_common(top)],
        "file_verdicts": dict(verdicts),
        "snapshot_diffs": snapshot_diffs(corpus / "snaps"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="공개 .proto 코퍼스 실측")
    parser.add_argument("--corpus", default="/workspace/.tmp-day43/corpus")
    parser.add_argument("--out", default=str(ROOT / "work" / "corpus-report.json"))
    parser.add_argument("--cloud-sample", type=int, default=220)
    parser.add_argument("--top", type=int, default=20)
    args = parser.parse_args(argv)
    report = probe(Path(args.corpus), cloud_sample=args.cloud_sample, top=args.top)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    m = report["model"]
    print(f"파일 {report['files_collected']}개 · 파싱 실패 {report['parse_failures']} · "
          f"메시지 {m['messages']:,} · 필드 {m['fields']:,} · enum {m['enums']:,}(값 {m['enum_values']:,}) · "
          f"서비스 {m['services']:,}(메서드 {m['methods']:,})")
    print(f"파싱 {report['parse_ms_total']}ms ({report['parse_ms_per_file']}ms/파일) · "
          f"lint {report['lint_ms_total']}ms ({report['lint_ms_per_file']}ms/파일)")
    print("심각도:", report["severity"], "· 걸린 규칙", report["rules_hit"], "종")
    print("파일 판정:", report["file_verdicts"])
    for item in report["top_rules"][:12]:
        print(f"  {item['severity']:5} {item['rule']:38} {item['count']:,}")
    for diff in report["snapshot_diffs"]:
        print(f"diff {diff['pair']}: breaking {diff['breaking']} · dangerous {diff['dangerous']} · "
              f"compatible {diff['compatible']} · hold {diff['hold']} "
              f"(파일 {diff['baseline_files']}→{diff['current_files']})")
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
