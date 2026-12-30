"""fix — 뜻을 바꾸지 않고 고칠 수 있는 것만 새 폴더에 고쳐 쓴다.

- 사실을 만들어내지 않는다: 없는 timestamp·supplier·license 를 지어내지 않는다.
- id·표기·참조처럼 기계적으로 정해지는 것만 바꾼다.
- 원본은 건드리지 않는다. `--out` 폴더가 이미 있으면 거부한다.
"""

from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass
from pathlib import Path

from .hashes import normalize_alg
from .purl import parse_purl
from .rule_defs import SCHEMA_URL, SUPPORTED_SPEC_VERSIONS
from .sbom import Bundle, SbomDoc
from .spdx_data import DEPRECATED_REPLACEMENT, LICENSE_IDS
from .spdx_expr import rewrite_deprecated

_SAFE_REF = re.compile(r"[^A-Za-z0-9._:@/+\-]")


@dataclass
class FixAction:
    rule: str
    file: str
    path: str
    description: str

    def to_dict(self) -> dict:
        return {"rule": self.rule, "file": self.file, "path": self.path,
                "description": self.description}


def _unique_ref(base: str, used: set[str]) -> str:
    cleaned = _SAFE_REF.sub("-", base).strip("-") or "component"
    cand = cleaned
    n = 2
    while cand in used:
        cand = f"{cleaned}-{n}"
        n += 1
    used.add(cand)
    return cand


def _iter_components(d: dict):
    """(부모 리스트, 인덱스, 컴포넌트) — components 와 중첩 components."""
    out = []

    def walk(lst, prefix):
        if not isinstance(lst, list):
            return
        for i, c in enumerate(lst):
            if not isinstance(c, dict):
                continue
            out.append((lst, i, c, f"{prefix}[{i}]"))
            walk(c.get("components"), f"{prefix}[{i}].components")

    walk(d.get("components"), "components")
    meta = d.get("metadata")
    if isinstance(meta, dict) and isinstance(meta.get("component"), dict):
        walk(meta.get("components"), "metadata.component.components")
    return out


def _all_components_including_meta(d: dict):
    out = _iter_components(d)
    meta = d.get("metadata")
    if isinstance(meta, dict) and isinstance(meta.get("component"), dict):
        out.append((None, -1, meta["component"], "metadata.component"))
    return out


def _build_alias_map(d: dict) -> dict[str, str]:
    alias: dict[str, str] = {}
    for _, _, comp, _ in _all_components_including_meta(d):
        ref = comp.get("bom-ref")
        if not isinstance(ref, str) or not ref:
            continue
        cands = []
        if isinstance(comp.get("purl"), str) and comp["purl"]:
            cands.append(comp["purl"])
        nm = comp.get("name")
        ver = comp.get("version")
        if isinstance(nm, str) and nm:
            cands.append(f"{nm}@{ver}" if ver else nm)
        for a in cands:
            alias.setdefault(a, ref)
    services = d.get("services")
    if isinstance(services, list):
        for s in services:
            if isinstance(s, dict) and isinstance(s.get("bom-ref"), str) and s["bom-ref"]:
                if isinstance(s.get("name"), str):
                    alias.setdefault(s["name"], s["bom-ref"])
    return alias


def _resolve_alias(value: str, known: set[str], alias: dict[str, str]) -> str | None:
    if value in known:
        return value
    if value in alias:
        return alias[value]
    for a, r in alias.items():
        if a.lower() == value.strip().lower():
            return r
    return None


def _fix_cyclonedx(doc: SbomDoc) -> tuple[dict, list[FixAction]]:
    d = copy.deepcopy(doc.data or {})
    acts: list[FixAction] = []

    def act(rule: str, path: str, desc: str):
        acts.append(FixAction(rule=rule, file=doc.file, path=path, description=desc))

    # --- 문서 머리
    if d.get("bomFormat") != "CycloneDX":
        old = d.get("bomFormat")
        d["bomFormat"] = "CycloneDX"
        act("doc-bomformat-missing", "bomFormat", f"bomFormat {old!r} → 'CycloneDX'")
    sv = str(d.get("specVersion") or "")
    if sv in SUPPORTED_SPEC_VERSIONS:
        want = SCHEMA_URL.format(v=sv)
        if d.get("$schema") is None:
            d = {"$schema": want, **d}
            act("doc-schema-missing", "$schema", f"$schema 추가: {want}")
        elif isinstance(d.get("$schema"), str):
            m = re.search(r"bom-(\d+\.\d+)\.schema\.json", d["$schema"])
            if m and m.group(1) != sv:
                d["$schema"] = want
                act("doc-schema-mismatch", "$schema", f"$schema → {want}")
    if "version" not in d:
        d["version"] = 1
        act("doc-version-missing", "version", "version = 1")

    # --- 컴포넌트 bom-ref (먼저 쳐서 그래프 참조를 풀 수 있게)
    used = {c.get("bom-ref") for _, _, c, _ in _all_components_including_meta(d)
            if isinstance(c.get("bom-ref"), str) and c.get("bom-ref")}
    for lst, i, comp, path in _all_components_including_meta(d):
        ref = comp.get("bom-ref")
        if isinstance(ref, str) and ref != ref.strip():
            new = ref.strip() or _unique_ref(ref.strip() or str(comp.get("name") or "component"), used)
            comp["bom-ref"] = new
            act("comp-bomref-whitespace", path + ".bom-ref", f"bom-ref 공백 제거 → {new!r}")
        elif ref is None or (isinstance(ref, str) and ref == ""):
            base = comp.get("purl") if isinstance(comp.get("purl"), str) and comp.get("purl") else None
            if not base:
                nm = comp.get("name") or "component"
                ver = comp.get("version")
                base = f"{nm}@{ver}" if ver else str(nm)
            new = _unique_ref(str(base), used)
            comp["bom-ref"] = new
            rule = "comp-bomref-empty" if ref == "" else "comp-bomref-missing"
            act(rule, path + ".bom-ref", f"bom-ref 생성: {new!r}")
    known = {c.get("bom-ref") for _, _, c, _ in _all_components_including_meta(d)
             if isinstance(c.get("bom-ref"), str)}
    services = d.get("services")
    if isinstance(services, list):
        for s in services:
            if isinstance(s, dict) and isinstance(s.get("bom-ref"), str):
                known.add(s["bom-ref"])
    alias = _build_alias_map(d)

    # --- 컴포넌트 표기
    for lst, i, comp, path in _all_components_including_meta(d):
        purl = comp.get("purl")
        if isinstance(purl, str) and purl:
            try:
                p = parse_purl(purl)
            except Exception:
                p = None
            if p is not None:
                newp = purl
                if not p.type_case_ok:
                    newp = "pkg:" + p.type + newp[4 + len(p.type_raw):]
                    act("comp-purl-type-case", path + ".purl", f"purl type 소문자 → {newp}")
                if not p.qualifiers_sorted:
                    newp = p.canonical()
                    act("comp-purl-qualifier-order", path + ".purl", f"purl qualifier 정렬 → {newp}")
                if newp != purl:
                    comp["purl"] = newp
        # externalReferences — 건드리지 않는다(비밀번호를 지우면 뜻이 바뀐다)

        # --- licenses
        lic_field = comp.get("licenses")
        if isinstance(lic_field, list):
            new_entries = []
            for j, entry in enumerate(lic_field):
                ep = f"{path}.licenses[{j}]"
                if not isinstance(entry, dict):
                    new_entries.append(entry)
                    continue
                if "expression" in entry and isinstance(entry["expression"], str):
                    new_expr, changed = rewrite_deprecated(entry["expression"])
                    if changed:
                        entry = dict(entry)
                        entry["expression"] = new_expr
                        act("lic-expression-deprecated", ep + ".expression",
                            f"{', '.join(changed)} → {new_expr}")
                    new_entries.append(entry)
                    continue
                lic = entry.get("license")
                if not isinstance(lic, dict):
                    new_entries.append(entry)
                    continue
                lid = lic.get("id")
                if isinstance(lid, str):
                    newlic = dict(lic)
                    newid = lid
                    if lid.endswith("+") and (lid[:-1] in LICENSE_IDS or lid in LICENSE_IDS):
                        newid = lid[:-1]
                        act("lic-id-plus", ep + ".license.id", f"{lid!r} → {newid!r}")
                    if newid not in LICENSE_IDS:
                        low = newid.lower()
                        canon = next((k for k in LICENSE_IDS if k.lower() == low), None)
                        if canon:
                            newid = canon
                            act("lic-id-case", ep + ".license.id", f"{lid!r} → {canon!r}")
                    if newid in LICENSE_IDS and LICENSE_IDS[newid]:
                        repl = DEPRECATED_REPLACEMENT.get(newid)
                        if repl:
                            if " WITH " in repl and set(newlic) <= {"id", "name"}:
                                entry = {"expression": repl}
                                new_entries.append(entry)
                                act("lic-id-deprecated", ep,
                                    f"license.id {newid!r} → expression {repl!r}")
                                continue
                            if " WITH " not in repl:
                                newid = repl
                                act("lic-id-deprecated", ep + ".license.id",
                                    f"{lid!r} → {repl!r}")
                    if newid != lid:
                        newlic["id"] = newid
                    new_entries.append({"license": newlic})
                else:
                    new_entries.append(entry)
            comp["licenses"] = new_entries

        # --- hashes
        hashes = comp.get("hashes")
        if isinstance(hashes, list):
            for j, h in enumerate(hashes):
                if not isinstance(h, dict):
                    continue
                hp = f"{path}.hashes[{j}]"
                alg = h.get("alg")
                if isinstance(alg, str) and alg:
                    norm = normalize_alg(alg)
                    if norm and norm != alg:
                        h["alg"] = norm
                        act("hash-alg-case", hp + ".alg", f"{alg!r} → {norm!r}")
                content = h.get("content")
                if isinstance(content, str) and any(c in "ABCDEF" for c in content):
                    h["content"] = content.lower()
                    act("hash-content-case", hp + ".content", "해시 16진수 소문자로")

    # --- dependency graph 참조 정리
    deps = d.get("dependencies")
    if isinstance(deps, list):
        for i, entry in enumerate(deps):
            if not isinstance(entry, dict):
                continue
            ref = entry.get("ref")
            if isinstance(ref, str) and ref not in known:
                r = _resolve_alias(ref, known, alias)
                if r is not None:
                    entry["ref"] = r
                    act("dep-alias-ref", f"dependencies[{i}].ref", f"{ref!r} → {r!r}")
            targets = entry.get("dependsOn")
            if isinstance(targets, list):
                new_targets = []
                seen = set()
                for t in targets:
                    if not isinstance(t, str):
                        continue
                    tt = t
                    if t not in known:
                        r = _resolve_alias(t, known, alias)
                        if r is not None:
                            tt = r
                            act("dep-alias-ref", f"dependencies[{i}].dependsOn", f"{t!r} → {r!r}")
                    if tt == entry.get("ref"):
                        if "dep-self-loop" not in {a.rule for a in acts}:
                            act("dep-self-loop", f"dependencies[{i}].dependsOn",
                                f"{tt!r} 자기 참조 제거")
                        continue
                    if tt in seen:
                        act("dep-duplicate-edge", f"dependencies[{i}].dependsOn", f"중복 {tt!r} 제거")
                        continue
                    seen.add(tt)
                    new_targets.append(tt)
                entry["dependsOn"] = new_targets
    return d, acts


def _fix_spdx(doc: SbomDoc) -> tuple[dict, list[FixAction]]:
    d = copy.deepcopy(doc.data or {})
    acts: list[FixAction] = []

    def act(rule: str, path: str, desc: str):
        acts.append(FixAction(rule=rule, file=doc.file, path=path, description=desc))

    pkgs = d.get("packages")
    if isinstance(pkgs, list):
        for i, pkg in enumerate(pkgs):
            if not isinstance(pkg, dict):
                continue
            for field in ("licenseConcluded", "licenseDeclared"):
                val = pkg.get(field)
                if isinstance(val, str) and val not in ("NONE", "NOASSERTION"):
                    new, changed = rewrite_deprecated(val)
                    if changed and new != val:
                        pkg[field] = new
                        act("spdx-license-deprecated", f"packages[{i}].{field}",
                            f"{', '.join(changed)} → {new}")
    return d, acts


def fix_document(doc: SbomDoc) -> tuple[dict | None, list[FixAction]]:
    if doc.format == "cyclonedx" and isinstance(doc.data, dict):
        return _fix_cyclonedx(doc)
    if doc.format == "spdx" and isinstance(doc.data, dict):
        return _fix_spdx(doc)
    return None, []


def write_fixed(bundle: Bundle, out_dir: Path | str) -> dict:
    """고칠 수 있는 문서만 out_dir 에 쓴다. out_dir 이 이미 있으면 거부."""
    out = Path(out_dir)
    if out.exists():
        raise FileExistsError(f"출력 폴더가 이미 있습니다: {out} (새 폴더만 씁니다)")
    out.mkdir(parents=True, exist_ok=False)
    written: list[str] = []
    actions: list[FixAction] = []
    for doc in bundle.all_docs():
        new_data, acts = fix_document(doc)
        if new_data is None:
            continue
        target = out / doc.file
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(new_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        written.append(doc.file)
        actions.extend(acts)
    return {"out_dir": str(out), "written": written,
            "actions": [a.to_dict() for a in actions], "action_count": len(actions)}
