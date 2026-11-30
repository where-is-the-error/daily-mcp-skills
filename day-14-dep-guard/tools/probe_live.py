#!/usr/bin/env python3
"""실측 — 살아 있는 레지스트리·OSV·deps.dev 를 지금 불러 숫자를 남긴다.

    python tools/probe_live.py            # tools/probe-result.json + 표

재는 것
1. 레지스트리에서 받은 패키지 수·버전 수·응답 시간
2. 같은 버전에 대해 OSV 가 준 조언 id 와 deps.dev 가 준 advisoryKey 가 겹치는 비율
   (두 출처가 서로를 확인해 주는가 — 한쪽만 믿으면 놓치는 것이 있는가)
3. 레지스트리 라이선스와 deps.dev 라이선스가 같은 비율
4. 예제 4종의 판정·점수·걸린 규칙 수와 검사 시간
5. 인기 이름 목록 자기 점검(거짓 양성)과 실제 패키지 이름에서의 오탐
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dep_guard import audit, fetch, manifest as manifest_module, resolve, spdx, typosquat  # noqa: E402
from dep_guard.models import canonical_name  # noqa: E402
from dep_guard.popular import POPULAR  # noqa: E402
from dep_guard.store import Store  # noqa: E402

NPM_SAMPLE = ["express", "lodash", "axios", "request", "left-pad"]
PYPI_SAMPLE = ["urllib3", "requests", "pyyaml", "ansible", "django"]
PROBE_VERSIONS = {
    ("npm", "express"): ["4.17.20", "4.22.3"],
    ("npm", "lodash"): ["4.17.20", "4.17.21"],
    ("npm", "axios"): ["0.21.4", "1.21.1"],
    ("npm", "request"): ["2.88.2"],
    ("npm", "left-pad"): ["1.3.0"],
    ("pypi", "urllib3"): ["1.26.4", "2.8.0"],
    ("pypi", "requests"): ["2.25.1", "2.34.2"],
    ("pypi", "pyyaml"): ["5.3.1", "6.0.4"],
    ("pypi", "ansible"): ["2.9.0"],
    ("pypi", "django"): ["2.2", "6.1.3"],
}
EXAMPLES = {
    "portfolio-app": ROOT / "examples" / "portfolio-app" / "package.json",
    "neutral-app": ROOT / "examples" / "neutral-app" / "package.json",
    "py-service": ROOT / "examples" / "py-service" / "requirements.txt",
    "legacy-requirements": ROOT / "examples" / "py-service" / "legacy-requirements.txt",
}


def probe_registry() -> list[dict]:
    rows = []
    for ecosystem, names in (("npm", NPM_SAMPLE), ("pypi", PYPI_SAMPLE)):
        for name in names:
            started = time.perf_counter()
            try:
                meta = (fetch.fetch_npm(name, limit=0) if ecosystem == "npm"
                        else fetch.fetch_pypi(name, limit=0))
            except fetch.FetchError as exc:
                rows.append({"ecosystem": ecosystem, "name": name, "error": str(exc)})
                continue
            elapsed = time.perf_counter() - started
            rows.append({
                "ecosystem": ecosystem, "name": name, "versions": len(meta.versions),
                "latest": meta.latest, "seconds": round(elapsed, 3),
                "unpacked_size_bytes": max((item.unpacked_size for item in meta.versions), default=0),
                "licenses": sorted({item.license for item in meta.versions if item.license}),
            })
    return rows


def probe_cross_check(rows: list[dict], per_package: int = 2) -> dict:
    """OSV 조언 id 와 deps.dev advisoryKey 를 같은 버전에서 맞대어 본다."""
    matched = total = license_agree = license_total = 0
    details = []
    for row in rows:
        if "error" in row:
            continue
        ecosystem, name = row["ecosystem"], row["name"]
        try:
            meta = (fetch.fetch_npm(name, limit=0) if ecosystem == "npm"
                    else fetch.fetch_pypi(name, limit=0))
        except fetch.FetchError:
            continue
        versions = PROBE_VERSIONS.get((ecosystem, name), [row["latest"]])
        versions = [version for version in dict.fromkeys(versions) if meta.version(version)]
        osv = fetch.query_osv(ecosystem, name, versions)
        depsdev_keys: dict[str, list[str]] = {}
        for version in versions:
            url = fetch.DEPSDEV_VERSION.format(system=fetch.DEPSDEV_SYSTEM[ecosystem],
                                               name=name, version=version)
            try:
                document = fetch.http_json(url)
            except fetch.FetchError:
                continue
            depsdev_keys[version] = [str(item.get("id")) for item in document.get("advisoryKeys") or []]
            licenses = [str(item) for item in document.get("licenses") or []]
            registry_license = meta.version(version).license if meta.version(version) else ""
            if licenses and registry_license:
                license_total += 1
                left = spdx.evaluate(registry_license)
                right = spdx.evaluate(" AND ".join(licenses))
                if {item.upper() for item in left.ids} == {item.upper() for item in right.ids}:
                    license_agree += 1
        for version in versions:
            osv_ids = {item.id for item in osv.get(version, [])}
            other = set(depsdev_keys.get(version, []))
            if not osv_ids and not other:
                continue
            total += 1
            overlap = len(osv_ids & other)
            if osv_ids == other:
                matched += 1
            details.append({"package": f"{ecosystem}:{name}@{version}", "osv": len(osv_ids),
                            "depsdev": len(other), "intersection": overlap})
    return {"versions_compared": total, "exact_match": matched,
            "advisory_key_agreement_pct": round(100 * matched / total, 1) if total else None,
            "license_compared": license_total, "license_agree": license_agree,
            "license_agreement_pct": round(100 * license_agree / license_total, 1) if license_total else None,
            "details": details}


def probe_audits() -> list[dict]:
    store = Store(ROOT / "data" / "packages")
    rows = []
    for label, path in EXAMPLES.items():
        started = time.perf_counter()
        document = manifest_module.detect(path)
        result = audit.audit(document, store)
        elapsed = (time.perf_counter() - started) * 1000
        rows.append({
            "example": label, "ecosystem": document.ecosystem, "deps": len(document.deps),
            "score": result.score, "verdict": result.verdict,
            "block": result.count("block"), "warn": result.count("warn"), "info": result.count("info"),
            "rule_evaluations": sum(report.evaluated for report in result.reports),
            "missing": result.missing, "ms": round(elapsed, 1),
        })
    return rows


def probe_typosquat() -> dict:
    self_hits = [name for ecosystem, names in POPULAR.items()
                 for name in names if typosquat.suspects(name, ecosystem)]
    real_names = sorted({path.stem for path in (ROOT / "data" / "packages" / "npm").glob("*.json")}
                        | {path.stem for path in (ROOT / "data" / "packages" / "pypi").glob("*.json")})
    real_hits = [(name, typosquat.suspects(name, "pypi" if name in (
        {path.stem for path in (ROOT / "data" / "packages" / "pypi").glob("*.json")}) else "npm"))
        for name in real_names]
    real_hits = [(name, found) for name, found in real_hits if found]
    probes = {"lodahs": "npm", "expres": "npm", "requsts": "pypi", "node_sass": "npm",
              "reqeusts": "pypi", "1odash": "npm"}
    detected = {name: typosquat.suspects(name, ecosystem) for name, ecosystem in probes.items()}
    scope_hits = {name: typosquat.scope_confusion(name, "npm") for name in ("@evil/react", "@types/react")}
    return {
        "popular_names": sum(len(items) for items in POPULAR.values()),
        "self_false_positives": self_hits,
        "snapshot_names_checked": len(real_names),
        "snapshot_false_positives": real_hits,
        "injected_typos": {name: [pair[0] for pair in found] for name, found in detected.items()},
        "injected_detected": sum(1 for found in detected.values() if found),
        "scope_probe": scope_hits,
    }


def main() -> int:
    store = Store(ROOT / "data" / "packages")
    print("1) 레지스트리 실측")
    rows = probe_registry()
    for row in rows:
        if "error" in row:
            print(f"   ! {row['ecosystem']}:{row['name']} — {row['error']}")
            continue
        print(f"   {row['ecosystem']}:{row['name']:<10} 버전 {row['versions']:>4} · "
              f"최신 {row['latest']:<12} · {row['seconds'] * 1000:6.0f}ms")

    print("2) OSV × deps.dev 교차 확인")
    cross = probe_cross_check(rows)
    print(f"   조언 키 비교 {cross['versions_compared']}개 버전 · 완전 일치 {cross['exact_match']} "
          f"({cross['advisory_key_agreement_pct']}%)")
    print(f"   라이선스 비교 {cross['license_compared']}개 · 일치 {cross['license_agree']} "
          f"({cross['license_agreement_pct']}%)")

    print("3) 예제 판정")
    audits = probe_audits()
    for row in audits:
        print(f"   {row['example']:<22} {row['score']:>3}/100 {row['verdict']} · "
              f"막음 {row['block']} 주의 {row['warn']} 참고 {row['info']} · {row['ms']}ms")

    print("4) 이름 유사성")
    names = probe_typosquat()
    print(f"   인기 이름 {names['popular_names']}개 자기 점검 → 거짓 양성 {len(names['self_false_positives'])}")
    print(f"   실제 스냅샷 이름 {names['snapshot_names_checked']}개 → 오탐 {len(names['snapshot_false_positives'])}")
    print(f"   심어 둔 오타 {len(names['injected_typos'])}개 → 탐지 {names['injected_detected']}")
    print(f"   스코프 혼동 점검 {names['scope_probe']}")

    payload = {
        "measured_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "registry": rows,
        "cross_check": cross,
        "audits": audits,
        "typosquat": names,
        "snapshot_stats": store.stats(),
    }
    out = ROOT / "tools" / "probe-result.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"저장: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
