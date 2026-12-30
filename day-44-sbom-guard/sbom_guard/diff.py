"""diff — 릴리스 전후 SBOM 을 견준다 (CycloneDX).

컴포넌트(신원=purl·bom-ref·name@version)의 추가·삭제·버전 변경, 라이선스 변경,
해시 변경, 의존성 간선 변화, 취약점 추가·삭제를 센다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .hashes import CDX_WEAK, normalize_alg
from .sbom import SbomDoc
from .spdx_expr import classify_license, parse_expression


def _comp_key(c: dict) -> str:
    if isinstance(c.get("purl"), str) and c["purl"]:
        return c["purl"]
    if isinstance(c.get("bom-ref"), str) and c["bom-ref"]:
        return c["bom-ref"]
    nm = c.get("name") or "?"
    ver = c.get("version")
    return f"{nm}@{ver}" if ver else str(nm)


def _comp_map(d: dict) -> dict[str, dict]:
    out: dict[str, dict] = {}
    stack = list(d.get("components") or []) if isinstance(d.get("components"), list) else []
    while stack:
        c = stack.pop()
        if not isinstance(c, dict):
            continue
        out.setdefault(_comp_key(c), c)
        sub = c.get("components")
        if isinstance(sub, list):
            stack.extend(sub)
    return out


def _license_tokens(c: dict) -> set[str]:
    out: set[str] = set()
    lic = c.get("licenses")
    if not isinstance(lic, list):
        return out
    for e in lic:
        if not isinstance(e, dict):
            continue
        if isinstance(e.get("expression"), str):
            res = parse_expression(e["expression"])
            if res.ids:
                out.update(res.ids)
            elif e["expression"].strip():
                out.add(e["expression"].strip())
        elif isinstance(e.get("license"), dict):
            l = e["license"]
            if isinstance(l.get("id"), str):
                out.add(l["id"])
            elif isinstance(l.get("name"), str):
                out.add(l["name"])
    return out


def _classes(tokens: set[str]) -> set[str]:
    return {classify_license(t) for t in tokens}


def _hashes(c: dict) -> dict[str, str]:
    out: dict[str, str] = {}
    if isinstance(c.get("hashes"), list):
        for h in c["hashes"]:
            if isinstance(h, dict) and isinstance(h.get("alg"), str):
                alg = normalize_alg(h["alg"]) or h["alg"]
                out[alg] = str(h.get("content") or "")
    return out


def _edges(d: dict) -> set[tuple[str, str]]:
    out: set[tuple[str, str]] = set()
    deps = d.get("dependencies")
    if isinstance(deps, list):
        for e in deps:
            if not isinstance(e, dict):
                continue
            ref = e.get("ref")
            for t in e.get("dependsOn") or []:
                if isinstance(ref, str) and isinstance(t, str):
                    out.add((ref, t))
    return out


@dataclass
class SbomDiff:
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    version_changed: list[dict] = field(default_factory=list)
    license_changed: list[dict] = field(default_factory=list)
    hash_changed: list[dict] = field(default_factory=list)
    new_copyleft: list[dict] = field(default_factory=list)
    new_weak_hash: list[dict] = field(default_factory=list)
    edges_added: list[tuple[str, str]] = field(default_factory=list)
    edges_removed: list[tuple[str, str]] = field(default_factory=list)
    vulns_added: list[str] = field(default_factory=list)
    vulns_removed: list[str] = field(default_factory=list)
    verdict: str = "UNCHANGED"

    def to_dict(self) -> dict:
        return {"verdict": self.verdict, "added": self.added, "removed": self.removed,
                "version_changed": self.version_changed, "license_changed": self.license_changed,
                "hash_changed": self.hash_changed, "new_copyleft": self.new_copyleft,
                "new_weak_hash": self.new_weak_hash,
                "edges_added": [list(e) for e in self.edges_added],
                "edges_removed": [list(e) for e in self.edges_removed],
                "vulns_added": self.vulns_added, "vulns_removed": self.vulns_removed}

    def summary_line(self) -> str:
        return (f"판정 {self.verdict} · 추가 {len(self.added)} · 삭제 {len(self.removed)} · "
                f"버전 변경 {len(self.version_changed)} · 라이선스 변경 {len(self.license_changed)} · "
                f"해시 변경 {len(self.hash_changed)} · 간선 +{len(self.edges_added)}/-{len(self.edges_removed)} · "
                f"취약점 +{len(self.vulns_added)}/-{len(self.vulns_removed)}")


def diff_sboms(base: SbomDoc, new: SbomDoc) -> SbomDiff:
    if not (base.is_cyclonedx and new.is_cyclonedx):
        raise ValueError("CycloneDX 문서 두 개만 견줄 수 있습니다")
    b, n = base.data or {}, new.data or {}
    bm, nm = _comp_map(b), _comp_map(n)
    out = SbomDiff()
    out.added = sorted(set(nm) - set(bm))
    out.removed = sorted(set(bm) - set(nm))
    risk = False
    for key in sorted(set(bm) & set(nm)):
        bc, nc = bm[key], nm[key]
        if bc.get("version") != nc.get("version"):
            out.version_changed.append({"key": key, "from": bc.get("version"),
                                        "to": nc.get("version")})
        bl, nl = _license_tokens(bc), _license_tokens(nc)
        if bl != nl:
            out.license_changed.append({"key": key, "from": sorted(bl), "to": sorted(nl)})
            if "network-copyleft" in _classes(nl) or "strong-copyleft" in _classes(nl):
                if not ("network-copyleft" in _classes(bl) or "strong-copyleft" in _classes(bl)):
                    out.new_copyleft.append({"key": key, "to": sorted(nl)})
                    risk = True
        bh, nh = _hashes(bc), _hashes(nc)
        if bh != nh:
            out.hash_changed.append({"key": key, "from": sorted(bh), "to": sorted(nh)})
            lost = set(bh) - set(nh)
            if lost:
                risk = True
            if any(bh[a] != nh[a] for a in set(bh) & set(nh)):
                risk = True   # 같은 버전·같은 알고리즘인데 해시가 다르다 — 내용이 바뀌었다
            for alg in nh:
                if alg in CDX_WEAK and alg not in bh:
                    out.new_weak_hash.append({"key": key, "alg": alg})
                    risk = True
    for key in out.added:
        nl = _license_tokens(nm[key])
        if "network-copyleft" in _classes(nl) or "strong-copyleft" in _classes(nl):
            out.new_copyleft.append({"key": key, "to": sorted(nl)})
            risk = True
    be, ne = _edges(b), _edges(n)
    out.edges_added = sorted(ne - be)
    out.edges_removed = sorted(be - ne)
    bv = {v.get("id") for v in (b.get("vulnerabilities") or []) if isinstance(v, dict) and v.get("id")}
    nv = {v.get("id") for v in (n.get("vulnerabilities") or []) if isinstance(v, dict) and v.get("id")}
    out.vulns_added = sorted(nv - bv)
    out.vulns_removed = sorted(bv - nv)
    if out.vulns_added:
        risk = True
    if risk:
        out.verdict = "INCREASED"
    elif out.removed or out.vulns_removed or out.edges_removed:
        out.verdict = "DECREASED"
    else:
        out.verdict = "UNCHANGED"
    return out
