"""레지스트리에서 사실을 받아 스냅샷으로 만든다 — 네트워크를 쓰는 유일한 파일.

    python -m dep_guard.fetch npm express lodash --limit 40
    python -m dep_guard.fetch pypi urllib3
    python -m dep_guard.fetch --manifest examples/portfolio-app/package.json

받는 곳 (모두 인증 없이 공개):
· npm  — https://registry.npmjs.org/{name}
· PyPI — https://pypi.org/pypi/{name}/json
· OSV  — https://api.osv.dev/v1/query (버전별 조언)
· deps.dev — https://api.deps.dev/v3/... (버전별 라이선스·조언 키)

받은 시각과 출처를 스냅샷에 적는다. 이 파일이 만든 스냅샷이 없으면 검사는 "모른다"고 말한다 —
빈손으로 통과시키지 않는다.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from . import manifest as manifest_module
from .models import Advisory, PackageMeta, VersionInfo, canonical_ecosystem, canonical_name
from .store import Store
from .versions import try_parse

USER_AGENT = "dep-guard/0.1 (read-only dependency pre-install check; +https://github.com/where-is-the-error/daily-mcp-skills)"
OSV_ECOSYSTEM = {"npm": "npm", "pypi": "PyPI"}
DEPSDEV_SYSTEM = {"npm": "npm", "pypi": "pypi"}
NPM_API = "https://registry.npmjs.org/{name}"
NPM_DOWNLOADS = "https://api.npmjs.org/downloads/point/last-month/{name}"
PYPI_API = "https://pypi.org/pypi/{name}/json"
OSV_QUERY = "https://api.osv.dev/v1/query"
DEPSDEV_VERSION = "https://api.deps.dev/v3/systems/{system}/packages/{name}/versions/{version}"


class FetchError(RuntimeError):
    pass


def http_json(url: str, payload: dict | None = None, timeout: float = 30.0) -> dict:
    data = None
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise FetchError(f"없는 패키지: {url}") from exc
        raise FetchError(f"HTTP {exc.code}: {url}") from exc
    except urllib.error.URLError as exc:
        raise FetchError(f"연결 실패: {url} ({exc.reason})") from exc


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


# ---------------------------------------------------------------- npm

def fetch_npm(name: str, limit: int = 60, keep: list[str] | None = None) -> PackageMeta:
    quoted = name.replace("/", "%2f")
    document = http_json(NPM_API.format(name=quoted))
    versions_block = document.get("versions") or {}
    times = document.get("time") or {}
    meta = PackageMeta(ecosystem="npm", name=document.get("name") or name, fetched_at=now_iso(),
                       sources=["registry.npmjs.org"], registry_url=f"https://www.npmjs.com/package/{name}",
                       latest=str((document.get("dist-tags") or {}).get("latest") or ""))
    repository = document.get("repository")
    if isinstance(repository, dict):
        meta.repository = str(repository.get("url") or "")
    elif isinstance(repository, str):
        meta.repository = repository
    if times.get("unpublished"):
        meta.notes.append("이 이름은 통째로 unpublish 된 적이 있습니다")

    rows = []
    for version, payload in versions_block.items():
        if not isinstance(payload, dict):
            continue
        rows.append((version, payload, times.get(version, "")))
    rows.sort(key=lambda row: row[2] or "")
    chosen = _keep_versions(rows, meta.latest, limit, keep or [])

    maintainers = 0
    for version, payload, published in chosen:
        license_value = payload.get("license")
        if isinstance(license_value, dict):
            license_text = str(license_value.get("type") or license_value.get("name") or "")
        else:
            license_text = str(license_value or "")
        scripts = payload.get("scripts") or {}
        parsed = try_parse(version)
        meta.versions.append(VersionInfo(
            version=version,
            published_at=published,
            deprecated=str(payload.get("deprecated") or ""),
            license=license_text,
            install_scripts={key: str(value) for key, value in scripts.items()
                             if key in {"preinstall", "install", "postinstall", "prepare", "prepublish"}},
            maintainers=len(payload.get("maintainers") or document.get("maintainers") or []),
            dependencies=len(payload.get("dependencies") or {}),
            unpacked_size=int(((payload.get("dist") or {}).get("unpackedSize") or 0)),
            prerelease=bool(parsed and parsed.pre),
        ))
        maintainers = max(maintainers, len(document.get("maintainers") or []))
    try:
        downloads = http_json(NPM_DOWNLOADS.format(name=quoted))
        meta.downloads_last_month = int(downloads.get("downloads") or 0)
    except FetchError:
        pass
    return meta


def _keep_versions(rows: list[tuple[str, dict, str]], latest: str, limit: int,
                   keep: list[str]) -> list[tuple[str, dict, str]]:
    """최근 limit 개 + 관심 버전은 나이가 많아도 남긴다."""
    ordered = list(rows) if not limit else list(rows[-limit:])
    seen = {row[0] for row in ordered}
    for row in rows:
        if row[0] in keep and row[0] not in seen:
            ordered.append(row)
            seen.add(row[0])
    ordered.sort(key=lambda row: row[2] or "")
    return ordered


# ---------------------------------------------------------------- PyPI

def fetch_pypi(name: str, limit: int = 60, keep: list[str] | None = None) -> PackageMeta:
    document = http_json(PYPI_API.format(name=name))
    info = document.get("info") or {}
    releases = document.get("releases") or {}
    meta = PackageMeta(ecosystem="pypi", name=info.get("name") or name, fetched_at=now_iso(),
                       sources=["pypi.org"], registry_url=f"https://pypi.org/project/{name}/",
                       latest=str(info.get("version") or ""))
    urls = info.get("project_urls") or {}
    for key in ("Source", "Source Code", "Repository", "Homepage", "Code"):
        if key in urls and str(urls[key]).startswith("http"):
            meta.repository = str(urls[key])
            break
    if info.get("yanked"):
        meta.notes.append("최신 배포가 yanked 상태입니다")

    rows = []
    for version, files in releases.items():
        if not files:
            rows.append((version, "", True, ""))
            continue
        published = min((item.get("upload_time_iso_8601") or item.get("upload_time") or "") for item in files)
        yanked = all(bool(item.get("yanked")) for item in files)
        rows.append((version, published, yanked, str(info.get("requires_python") or "")))
    rows.sort(key=lambda row: (row[1] or ""))
    chosen = rows[-limit:] if limit else rows
    wanted = set(keep or [])
    present = {row[0] for row in chosen}
    chosen = chosen + [row for row in rows if row[0] in wanted and row[0] not in present]
    chosen.sort(key=lambda row: (row[1] or ""))
    latest_seen = ""
    for version, published, yanked, requires_python in chosen:
        parsed = try_parse(version)
        if parsed and not parsed.pre:
            latest_seen = version
        meta.versions.append(VersionInfo(
            version=version,
            published_at=published or "",
            license=str(info.get("license") or ""),
            yanked=yanked,
            unpacked_size=0,
            requires_python=requires_python,
            prerelease=bool(parsed and parsed.pre),
        ))
    if not meta.latest and latest_seen:
        meta.latest = latest_seen
    return meta


# ---------------------------------------------------------------- OSV · deps.dev

def query_osv(ecosystem: str, name: str, versions: list[str]) -> dict[str, list[Advisory]]:
    out: dict[str, list[Advisory]] = {}
    for version in versions:
        try:
            document = http_json(OSV_QUERY, {
                "package": {"name": name, "ecosystem": OSV_ECOSYSTEM[ecosystem]},
                "version": version,
            })
        except FetchError:
            continue
        advisories = []
        for vuln in document.get("vulns") or []:
            advisories.append(_advisory_from(vuln, ecosystem, name))
        out[version] = advisories
    return out


def _advisory_from(vuln: dict, ecosystem: str, name: str) -> Advisory:
    severity = ""
    database_specific = vuln.get("database_specific") or {}
    if isinstance(database_specific, dict):
        severity = str(database_specific.get("severity") or "")
    if not severity:
        for item in vuln.get("severity") or []:
            score = str(item.get("score") or "")
            severity = _cvss_band(score) or severity
    fixed = ""
    for affected in vuln.get("affected") or []:
        package = affected.get("package") or {}
        if str(package.get("name", "")).lower() != name.lower():
            continue
        if str(package.get("ecosystem", "")).lower() != OSV_ECOSYSTEM[ecosystem].lower():
            continue
        for range_block in affected.get("ranges") or []:
            for event in range_block.get("events") or []:
                value = str(event.get("fixed") or "")
                if value and (not fixed or _older(value, fixed)):
                    fixed = value
    summary = str(vuln.get("summary") or "")
    aliases = [str(item) for item in (vuln.get("aliases") or [])]
    return Advisory(
        id=str(vuln.get("id") or ""),
        summary=summary[:240],
        severity=(severity or "UNKNOWN").upper().replace("MEDIUM", "MODERATE"),
        aliases=aliases,
        fixed=fixed,
        withdrawn=bool(vuln.get("withdrawn")),
        malware=str(vuln.get("id", "")).startswith("MAL-") or "malware" in summary.lower(),
        url=f"https://osv.dev/vulnerability/{vuln.get('id', '')}",
    )


def _cvss_band(score: str) -> str:
    numbers = re.findall(r"/(AV|AC|PR|UI|S|C|I|A):", score)
    if numbers:
        return ""  # 벡터만으로 점수를 지어내지 않는다
    try:
        value = float(score)
    except ValueError:
        return ""
    if value >= 9.0:
        return "CRITICAL"
    if value >= 7.0:
        return "HIGH"
    if value >= 4.0:
        return "MODERATE"
    if value > 0:
        return "LOW"
    return ""


def _older(left: str, right: str) -> bool:
    a, b = try_parse(left), try_parse(right)
    if a is None or b is None:
        return left < right
    return a < b


def fetch_depsdev(ecosystem: str, name: str, versions: list[str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for version in versions:
        url = DEPSDEV_VERSION.format(system=DEPSDEV_SYSTEM[ecosystem], name=name, version=version)
        try:
            document = http_json(url)
        except FetchError:
            continue
        out[version] = [str(item) for item in document.get("licenses") or []]
    return out


# ---------------------------------------------------------------- 조립

def enrich(meta: PackageMeta, versions: list[str] | None = None, osv: bool = True) -> PackageMeta:
    """관심 버전(없으면 최신)에 대해 OSV 조언과 deps.dev 라이선스를 덧붙인다."""
    wanted: list[str] = []
    for item in [meta.latest] + list(versions or []):
        if item and item not in wanted and meta.version(item):
            wanted.append(item)
    if not wanted:
        return meta
    if osv:
        advisories = query_osv(meta.ecosystem, meta.name, wanted)
        for version, items in advisories.items():
            info = meta.version(version)
            if info is not None:
                info.advisories = items
                info.advisory_checked = True
        if "api.osv.dev" not in meta.sources:
            meta.sources.append("api.osv.dev")
    licenses = fetch_depsdev(meta.ecosystem, meta.name, wanted)
    for version, values in licenses.items():
        info = meta.version(version)
        if info is not None:
            info.licenses_depsdev = values
    if licenses and "api.deps.dev" not in meta.sources:
        meta.sources.append("api.deps.dev")
    return meta


def trim(meta: PackageMeta, limit: int, keep: list[str]) -> PackageMeta:
    """최근 limit 개 + keep 에 적힌 버전만 남긴다 (나이 순서 유지)."""
    if not limit:
        return meta
    versions = list(meta.versions)
    kept = versions[-limit:]
    present = {item.version for item in kept}
    for item in versions:
        if item.version in keep and item.version not in present:
            kept.append(item)
            present.add(item.version)
    kept.sort(key=lambda item: item.published_at or "")
    meta.versions = kept
    return meta


def fetch_package(ecosystem: str, name: str, versions: list[str] | None = None,
                  limit: int = 60, osv: bool = True, store: Store | None = None) -> PackageMeta:
    eco = canonical_ecosystem(ecosystem)
    meta = (fetch_npm(name, limit, versions) if eco == "npm"
            else fetch_pypi(name, limit, versions))
    meta = enrich(meta, versions, osv=osv)
    if store is not None:
        store.save(meta)
    return meta


def fetch_manifest(path: str | Path, limit: int = 30, osv: bool = True,
                   store: Store | None = None, workers: int = 4) -> list[PackageMeta]:
    from . import resolve as resolve_module

    manifest = manifest_module.detect(path)
    targets: list[tuple[str, list[str]]] = []
    for dep in manifest.deps:
        meta = store.load(dep.ecosystem, dep.name) if store else None
        requirement = resolve_module.requirement_for(dep)
        resolved = None
        if meta is not None:
            resolved = resolve_module.resolve_version(meta, requirement)
        targets.append((dep.name, [item for item in [resolved] if item]))

    def work(item: tuple[str, list[str]]) -> PackageMeta | None:
        name, versions = item
        try:
            return fetch_package(manifest.ecosystem, name, versions, limit=limit, osv=osv)
        except FetchError as exc:
            print(f"  ! {name}: {exc}", file=sys.stderr)
            return None

    results: list[PackageMeta] = []
    unique: dict[str, list[str]] = {}
    for name, versions in targets:
        bucket = unique.setdefault(name, [])
        for version in versions:
            if version not in bucket:
                bucket.append(version)
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for meta in pool.map(work, list(unique.items())):
            if meta is not None:
                results.append(meta)
                if store is not None:
                    store.save(meta)
    return results


# ---------------------------------------------------------------- CLI

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dep-guard-fetch",
                                     description="레지스트리에서 패키지 사실을 받아 스냅샷으로 저장합니다.")
    parser.add_argument("ecosystem", nargs="?", help="npm 또는 pypi")
    parser.add_argument("names", nargs="*", help="패키지 이름")
    parser.add_argument("--versions", default="", help="쉼표로 구분한 관심 버전 (OSV·deps.dev 조회)")
    parser.add_argument("--manifest", default="", help="매니페스트 경로 — 그 안의 의존성을 전부 받는다")
    parser.add_argument("--limit", type=int, default=60, help="보관할 최근 버전 수 (기본 60)")
    parser.add_argument("--data", default="", help="스냅샷 폴더 (기본 data/packages)")
    parser.add_argument("--no-osv", action="store_true", help="OSV 조회를 건너뛴다")
    args = parser.parse_args(argv)

    store = Store(args.data or None)
    versions = [item.strip() for item in args.versions.split(",") if item.strip()]
    if args.manifest:
        metas = fetch_manifest(args.manifest, limit=args.limit, osv=not args.no_osv, store=store)
        for meta in metas:
            print(f"{meta.ecosystem}:{meta.name} — 버전 {len(meta.versions)} · 최신 {meta.latest} "
                  f"· 조언 {sum(len(item.advisories) for item in meta.versions)}")
        print(f"저장: {store.root}")
        return 0 if metas else 2

    if not args.ecosystem or not args.names:
        parser.print_help()
        return 2
    try:
        eco = canonical_ecosystem(args.ecosystem)
    except ValueError as exc:
        print(f"! {exc}", file=sys.stderr)
        return 2
    failures = 0
    for name in args.names:
        try:
            meta = fetch_package(eco, name, versions, limit=args.limit, osv=not args.no_osv, store=store)
        except FetchError as exc:
            print(f"! {name}: {exc}", file=sys.stderr)
            failures += 1
            continue
        advisories = sum(len(item.advisories) for item in meta.versions)
        print(f"{eco}:{canonical_name(name, eco)} — 버전 {len(meta.versions)} · 최신 {meta.latest} "
              f"· 조언 {advisories} · 출처 {', '.join(meta.sources)}")
    print(f"저장: {store.root}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
