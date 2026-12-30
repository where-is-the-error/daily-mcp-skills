#!/usr/bin/env python3
"""공개 SBOM 코퍼스 실측 — 문서 수·컴포넌트·판정·규칙별 걸림을 센다.

    python3 tools/corpus_probe.py --corpus /path/to/corpus --out work/corpus-report.json

코퍼스 구성(저장소에 넣지 않는다 — 라이선스가 각각 다르다):
  corpus/bom-examples/                      CycloneDX/bom-examples (CC0-1.0)
  corpus/snaps/core-java/src/test/resources CycloneDX/cyclonedx-core-java 테스트 BOM (Apache-2.0)
  corpus/snaps/spdx-examples/               spdx/spdx-examples (GPL-3.0 — 읽기만)
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sbom_guard.audit import score_of, verdict_of, _count_components  # noqa: E402
from sbom_guard.lint import lint_doc  # noqa: E402
from sbom_guard.rule_defs import HOLD, NOTE, RULES, WARN, BLOCK  # noqa: E402
from sbom_guard.sbom import load_file  # noqa: E402


def collect_groups(corpus: Path) -> dict[str, list[Path]]:
    groups: dict[str, list[Path]] = {}
    bom = corpus / "bom-examples"
    if bom.is_dir():
        groups["bom-examples"] = sorted(bom.rglob("*.json"))
    core = corpus / "snaps" / "core-java" / "src" / "test" / "resources"
    if core.is_dir():
        groups["core-java"] = sorted(core.rglob("*.json"))
    spdx = corpus / "snaps" / "spdx-examples"
    if spdx.is_dir():
        groups["spdx-examples"] = sorted(spdx.rglob("*.json"))
    return groups


def probe_group(files: list[Path]) -> dict:
    t0 = time.perf_counter()
    fmts: Counter = Counter()
    versions: Counter = Counter()
    sev: Counter = Counter()
    rules: Counter = Counter()
    verdicts: Counter = Counter()
    parse_fail = 0
    components = edges = vulns = packages = 0
    per_file: list[dict] = []
    for p in files:
        try:
            doc = load_file(p)
            findings = lint_doc(doc)
        except Exception as exc:  # pragma: no cover
            parse_fail += 1
            per_file.append({"file": p.name, "error": repr(exc)})
            continue
        fmts[doc.format] += 1
        if doc.spec_version:
            versions[doc.spec_version] += 1
        counts = {BLOCK: 0, WARN: 0, NOTE: 0, HOLD: 0}
        for f in findings:
            sev[f.severity] += 1
            rules[f.rule] += 1
            counts[f.severity] += 1
        verdicts[verdict_of(counts)] += 1
        if doc.format == "cyclonedx":
            d = doc.data or {}
            components += _count_components(d)
            deps = d.get("dependencies")
            if isinstance(deps, list):
                for e in deps:
                    if isinstance(e, dict) and isinstance(e.get("dependsOn"), list):
                        edges += len(e["dependsOn"])
            v = d.get("vulnerabilities")
            if isinstance(v, list):
                vulns += len(v)
        elif doc.format == "spdx":
            pk = (doc.data or {}).get("packages")
            if isinstance(pk, list):
                packages += len(pk)
        per_file.append({"file": p.name, "format": doc.format, "spec": doc.spec_version,
                         "blocks": counts[BLOCK], "warns": counts[WARN],
                         "notes": counts[NOTE], "holds": counts[HOLD],
                         "rules": sorted({f.rule for f in findings})})
    ms = time.perf_counter() - t0
    return {
        "files": len(files),
        "formats": dict(fmts),
        "spec_versions": dict(sorted(versions.items())),
        "parse_failures": parse_fail,
        "components": components,
        "edges": edges,
        "vulnerabilities": vulns,
        "spdx_packages": packages,
        "severity": dict(sev),
        "rules_hit": len(rules),
        "top_rules": rules.most_common(18),
        "verdicts": dict(verdicts),
        "ms_total": round(ms * 1000, 1),
        "ms_per_file": round(ms * 1000 / max(1, len(files)), 2),
        "files_with_block": sum(1 for x in per_file if x.get("blocks", 0) > 0),
        "per_file": per_file,
    }


def labeled_summary(group: dict) -> dict:
    """core-java 의 valid-*/invalid-* 이름표와 우리 block 판정을 견준다."""
    valid = [x for x in group["per_file"] if x["file"].startswith("valid-")]
    invalid = [x for x in group["per_file"] if x["file"].startswith("invalid-")]
    valid_blocked = [x for x in valid if x.get("blocks", 0) > 0]
    invalid_blocked = [x for x in invalid if x.get("blocks", 0) > 0]
    invalid_missed = [x for x in invalid if x.get("blocks", 0) == 0]
    return {
        "valid_files": len(valid),
        "valid_with_block": len(valid_blocked),
        "valid_blocked_rules": Counter(
            r for x in valid_blocked for r in x.get("rules", [])
            if RULES[r].severity == BLOCK).most_common(12),
        "valid_blocked_samples": [x["file"] for x in valid_blocked[:12]],
        "invalid_files": len(invalid),
        "invalid_with_block": len(invalid_blocked),
        "invalid_block_recall": round(100.0 * len(invalid_blocked) / max(1, len(invalid)), 1),
        "invalid_missed": [x["file"] for x in invalid_missed[:30]],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    corpus = Path(args.corpus).expanduser().resolve()
    groups = collect_groups(corpus)
    report: dict = {"corpus": str(corpus), "groups": {}}
    for name, files in groups.items():
        g = probe_group(files)
        report["groups"][name] = g
        print(f"== {name}: files {g['files']} · formats {g['formats']} · "
              f"sev {g['severity']} · verdicts {g['verdicts']} · "
              f"ms/file {g['ms_per_file']}")
        print("   top rules:", g["top_rules"][:8])
    if "core-java" in report["groups"]:
        lab = labeled_summary(report["groups"]["core-java"])
        report["labeled"] = lab
        print("== labeled(core-java):", {k: v for k, v in lab.items() if not isinstance(v, list)})
        print("   valid blocked:", lab["valid_blocked_samples"][:8])
        print("   invalid missed:", lab["invalid_missed"][:12])
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("wrote", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
