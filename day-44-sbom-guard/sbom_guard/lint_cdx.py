"""CycloneDX 문서 검사 — doc · meta · comp · dep · lic · hash · vex · complete."""

from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import urlsplit

from . import graph as graph_mod
from .cpe import check_cpe
from .errors import PurlError
from .finding import Finding, make_finding
from .hashes import CDX_WEAK, cdx_allowed, hex_problem, normalize_alg
from .purl import parse_purl
from .rule_defs import (SUPPORTED_SPEC_VERSIONS, TOP_FIELDS_BY_VERSION)
from .sbom import SbomDoc
from .spdx_data import LICENSE_IDS
from .spdx_expr import classify_license, parse_expression

COMPONENT_TYPES = {
    "application", "framework", "library", "container", "platform", "operating-system",
    "device", "device-driver", "firmware", "file", "machine-learning-model", "data",
    "cryptographic-asset",
}
SCOPES = {"required", "optional", "excluded"}
_EXTREF_12 = ["vcs", "issue-tracker", "website", "advisories", "bom", "mailing-list", "social",
              "chat", "documentation", "support", "distribution", "license", "build-meta",
              "build-system", "other"]
_EXTREF_14 = ["vcs", "issue-tracker", "website", "advisories", "bom", "mailing-list", "social",
              "chat", "documentation", "support", "distribution", "license", "build-meta",
              "build-system", "release-notes", "other"]
_EXTREF_15 = ["vcs", "issue-tracker", "website", "advisories", "bom", "mailing-list", "social",
              "chat", "documentation", "support", "distribution", "distribution-intake", "license",
              "build-meta", "build-system", "release-notes", "security-contact", "model-card", "log",
              "configuration", "evidence", "formulation", "attestation", "threat-model",
              "adversary-model", "risk-assessment", "vulnerability-assertion",
              "exploitability-statement", "pentest-report", "static-analysis-report",
              "dynamic-analysis-report", "runtime-analysis-report", "component-analysis-report",
              "maturity-report", "certification-report", "codified-infrastructure",
              "quality-metrics", "poam", "other"]
_EXTREF_16 = _EXTREF_15 + ["source-distribution", "electronic-signature", "digital-signature",
                           "rfc-9116"]
_EXTREF_17 = _EXTREF_16 + ["patent", "patent-family", "patent-assertion", "citation"]
EXTREF_TYPES_BY_VERSION = {
    "1.2": set(_EXTREF_12), "1.3": set(_EXTREF_12), "1.4": set(_EXTREF_14),
    "1.5": set(_EXTREF_15), "1.6": set(_EXTREF_16), "1.7": set(_EXTREF_17),
}
EXTREF_TYPES = set(_EXTREF_17)   # 모든 버전 합집합
LIFECYCLE_PHASES = {"design", "pre-build", "build", "post-build", "operations", "discovery",
                    "decommission"}
PATCH_TYPES = {"unofficial", "monkey", "backport", "cherry-pick"}
ISSUE_TYPES = {"defect", "enhancement", "security"}
DATA_FLOWS = {"inbound", "outbound", "bi-directional", "unknown"}
AGGREGATES = {"complete", "incomplete", "incomplete_first_party_only",
              "incomplete_first_party_proprietary_only", "incomplete_first_party_opensource_only",
              "incomplete_third_party_only", "incomplete_third_party_proprietary_only",
              "incomplete_third_party_opensource_only", "unknown", "not_specified"}
VEX_STATES = {"resolved", "resolved_with_pedigree", "exploitable", "in_triage", "false_positive",
              "not_affected"}
VEX_JUSTIFICATIONS = {"code_not_present", "code_not_reachable", "requires_configuration",
                      "requires_dependency", "requires_environment", "protected_by_compiler",
                      "protected_at_runtime", "protected_at_perimeter",
                      "protected_by_mitigating_control"}
VEX_RATING_METHODS = {"CVSSv2", "CVSSv3", "CVSSv31", "CVSSv4", "OWASP", "SSVC", "other"}
ALL_TOP_FIELDS = set().union(*TOP_FIELDS_BY_VERSION.values())

_UUID_RE = re.compile(r"^urn:uuid:([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})$")
_RFC3339_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$")
_SCHEMA_VER_RE = re.compile(r"bom-(\d+\.\d+)\.schema\.json")


def _is_rfc3339(s) -> bool:
    if not isinstance(s, str) or not _RFC3339_RE.match(s):
        return False
    try:
        datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


_SAFE_URL_USERS = {"git", "hg", "svn", "anon", "anonymous", "public", "guest", "user"}
_TOKEN_RE = re.compile(r"^(ghp_|gho_|ghs_|github_pat_|glpat-|x-access-token|x-token-auth|AKIA|ASIA|Bearer|token)", re.I)


def _url_has_credentials(parts) -> bool:
    """URL 에 비밀번호가 있거나, 사용자 이름이 토큰처럼 생겼을 때만 계정·비밀로 본다.

    `git+ssh://git@github.com/…` 의 `git` 처럼 공개 저장소 관례인 이름은 아니다.
    """
    if parts.password:
        return True
    if not parts.username:
        return False
    user = parts.username
    if user.lower() in _SAFE_URL_USERS:
        return False
    if _TOKEN_RE.match(user):
        return True
    if len(user) >= 20:
        return True
    return False


class _Ctx:
    def __init__(self, doc: SbomDoc):
        self.doc = doc
        self.file = doc.file
        self.data = doc.data or {}
        self.out: list[Finding] = []
        self.spec = str(self.data.get("specVersion") or "")

    def add(self, rule: str, message: str, path: str = "", target: str = ""):
        self.out.append(make_finding(rule, message, file=self.file, path=path, target=target))


def _component_items(ctx: _Ctx) -> list[tuple[str, dict]]:
    """metadata.component + components(중첩 포함) 를 (경로, 컴포넌트) 로."""
    items: list[tuple[str, dict]] = []

    def add_list(lst, prefix: str):
        if not isinstance(lst, list):
            return
        for i, comp in enumerate(lst):
            if not isinstance(comp, dict):
                continue
            path = f"{prefix}[{i}]"
            items.append((path, comp))
            add_list(comp.get("components"), path + ".components")

    meta = ctx.data.get("metadata")
    if isinstance(meta, dict) and isinstance(meta.get("component"), dict):
        mc = meta["component"]
        items.append(("metadata.component", mc))
        add_list(mc.get("components"), "metadata.component.components")
    add_list(ctx.data.get("components"), "components")
    return items


# ---------------------------------------------------------------- doc


def _lint_doc(ctx: _Ctx):
    d = ctx.data
    bf = d.get("bomFormat")
    if bf is None:
        ctx.add("doc-bomformat-missing", "bomFormat 이 없다", "bomFormat")
    elif bf != "CycloneDX":
        ctx.add("doc-bomformat-missing", f"bomFormat 이 CycloneDX 가 아니다: {bf!r}", "bomFormat")
    sv = d.get("specVersion")
    if sv is None:
        ctx.add("doc-specversion-missing", "specVersion 이 없다", "specVersion")
    elif str(sv) not in SUPPORTED_SPEC_VERSIONS:
        ctx.add("doc-specversion-unknown",
                f"specVersion {sv!r} — 1.2~1.7 만 읽는다", "specVersion")
    serial = d.get("serialNumber")
    if serial is None:
        ctx.add("doc-serialnumber-missing", "serialNumber 가 없다", "serialNumber")
    elif not isinstance(serial, str) or not _UUID_RE.match(serial):
        ctx.add("doc-serialnumber-invalid",
                f"serialNumber 가 urn:uuid:<UUID> 형식이 아니다: {serial!r}", "serialNumber")
    else:
        m = _UUID_RE.match(serial)
        u = m.group(1)
        if u[14].lower() != "4":
            ctx.add("doc-serialnumber-not-v4",
                    f"UUID {u} 의 버전이 4 가 아니다", "serialNumber")
    ver = d.get("version")
    if ver is None:
        ctx.add("doc-version-missing", "version 이 없다", "version")
    elif isinstance(ver, bool) or not isinstance(ver, int) or ver < 1:
        ctx.add("doc-version-invalid", f"version 이 1 이상의 정수가 아니다: {ver!r}", "version")
    schema = d.get("$schema")
    if schema is None:
        ctx.add("doc-schema-missing", "$schema 가 없다", "$schema")
    elif isinstance(schema, str) and str(sv) in SUPPORTED_SPEC_VERSIONS:
        m = _SCHEMA_VER_RE.search(schema)
        if m and m.group(1) != str(sv):
            ctx.add("doc-schema-mismatch",
                    f"$schema 는 bom-{m.group(1)} 인데 specVersion 은 {sv}", "$schema")
    for key in d:
        if key not in ALL_TOP_FIELDS:
            ctx.add("doc-top-field-unknown", f"모르는 최상위 필드 {key!r}", key)
        elif str(sv) in SUPPORTED_SPEC_VERSIONS and key not in TOP_FIELDS_BY_VERSION[str(sv)]:
            ctx.add("doc-top-field-version",
                    f"{key!r} 는 specVersion {sv} 에 없다", key)
    if not any(d.get(k) for k in ("components", "services", "vulnerabilities", "compositions",
                                   "formulation", "declarations")):
        ctx.add("doc-empty", "components·services·vulnerabilities·compositions 가 모두 비었다", "$")


# ---------------------------------------------------------------- meta


def _tool_entries(tools) -> list[tuple[str, dict]]:
    out: list[tuple[str, dict]] = []
    if isinstance(tools, list):
        for i, t in enumerate(tools):
            if isinstance(t, dict):
                out.append((f"metadata.tools[{i}]", t))
    elif isinstance(tools, dict):
        for key in ("components", "services"):
            lst = tools.get(key)
            if isinstance(lst, list):
                for i, t in enumerate(lst):
                    if isinstance(t, dict):
                        out.append((f"metadata.tools.{key}[{i}]", t))
    return out


def _lint_meta(ctx: _Ctx) -> dict | None:
    d = ctx.data
    meta = d.get("metadata")
    if not isinstance(meta, dict):
        ctx.add("meta-missing", "metadata 가 없다", "metadata")
        return None
    ts = meta.get("timestamp")
    if ts is None:
        ctx.add("meta-timestamp-missing", "metadata.timestamp 가 없다", "metadata.timestamp")
    elif not _is_rfc3339(ts):
        ctx.add("meta-timestamp-invalid",
                f"timestamp 가 RFC 3339 시각이 아니다: {ts!r}", "metadata.timestamp")
    elif not str(ts).endswith("Z"):
        ctx.add("meta-timestamp-not-utc",
                f"timestamp 가 UTC(Z) 가 아니다: {ts}", "metadata.timestamp")
    tools = meta.get("tools")
    if tools is None:
        ctx.add("meta-tools-missing", "metadata.tools 가 없다", "metadata.tools")
    elif (isinstance(tools, list) and not tools) or (isinstance(tools, dict) and not tools):
        ctx.add("meta-tools-empty", "metadata.tools 가 비었다", "metadata.tools")
    else:
        entries = _tool_entries(tools)
        if not entries and isinstance(tools, dict):
            ctx.add("meta-tools-empty", "metadata.tools 에 도구가 없다", "metadata.tools")
        for path, tool in entries:
            name = tool.get("name")
            if not name:
                ctx.add("meta-tool-name-missing", "tool 에 name 이 없다", path)
            if not tool.get("version"):
                ctx.add("meta-tool-version-missing", f"tool {name or '?'} 에 version 이 없다", path)
    mc = meta.get("component")
    if not isinstance(mc, dict):
        ctx.add("meta-component-missing", "metadata.component 이 없다", "metadata.component")
    else:
        ref = mc.get("bom-ref")
        if not isinstance(ref, str) or ref == "":
            ctx.add("meta-component-bomref-missing",
                    "metadata.component 에 bom-ref 가 없다", "metadata.component")
    if "supplier" not in meta:
        ctx.add("meta-supplier-missing", "metadata.supplier 가 없다", "metadata")
    lifecycles = meta.get("lifecycles")
    if isinstance(lifecycles, list):
        for i, lc in enumerate(lifecycles):
            if not isinstance(lc, dict):
                continue
            phase = lc.get("phase")
            if phase is not None and phase not in LIFECYCLE_PHASES:
                ctx.add("meta-lifecycle-unknown", f"lifecycle phase {phase!r} 가 사양 밖이다",
                        f"metadata.lifecycles[{i}]")
    return meta


# ---------------------------------------------------------------- comp


def _lint_component(ctx: _Ctx, path: str, comp: dict):
    ctype = comp.get("type")
    if ctype is None:
        ctx.add("comp-type-missing", "type 이 없다", path + ".type")
    elif ctype not in COMPONENT_TYPES:
        ctx.add("comp-type-unknown", f"type {ctype!r} 가 사양 enum 밖이다", path + ".type",
                target=str(comp.get("name") or ""))
    name = comp.get("name")
    if not isinstance(name, str) or not name.strip():
        ctx.add("comp-name-missing", "name 이 없다", path + ".name")
    version = comp.get("version")
    if version is None or version == "":
        ctx.add("comp-version-missing", f"{name or '(이름 없음)'} 에 version 이 없다", path + ".version",
                target=str(name or ""))
    ref = comp.get("bom-ref")
    if ref is None:
        ctx.add("comp-bomref-missing", f"{name or '(이름 없음)'} 에 bom-ref 가 없다", path + ".bom-ref",
                target=str(name or ""))
    elif isinstance(ref, str) and ref == "":
        ctx.add("comp-bomref-empty", f"{name or '(이름 없음)'} 의 bom-ref 가 빈 문자열이다", path + ".bom-ref",
                target=str(name or ""))
    elif isinstance(ref, str) and ref != ref.strip():
        ctx.add("comp-bomref-whitespace", f"bom-ref {ref!r} 앞뒤에 공백이 있다", path + ".bom-ref",
                target=ref.strip())
    purl_s = comp.get("purl")
    if isinstance(purl_s, str) and purl_s:
        try:
            p = parse_purl(purl_s)
        except PurlError as exc:
            rule = {"encoding": "comp-purl-percent-invalid", "subpath": "comp-purl-subpath-traversal",
                    "name": "comp-purl-invalid", "type": "comp-purl-invalid"}.get(
                        exc.kind, "comp-purl-invalid")
            ctx.add(rule, f"{exc.message}", path + ".purl", target=str(name or ""))
        else:
            if not p.type_case_ok:
                ctx.add("comp-purl-type-case",
                        f"purl type {p.type_raw!r} 이 대문자다", path + ".purl", target=purl_s)
            if not p.qualifiers_sorted:
                ctx.add("comp-purl-qualifier-order",
                        f"qualifier 순서 {p.qualifier_order} 가 키 순서가 아니다", path + ".purl",
                        target=purl_s)
            if (p.version is not None and isinstance(version, str) and version
                    and p.version != version):
                ctx.add("comp-purl-version-mismatch",
                        f"purl 버전 {p.version} ≠ component.version {version}", path + ".purl",
                        target=str(name or ""))
            if isinstance(name, str) and name:
                candidates = {p.name.casefold()}
                if p.namespace:
                    candidates.add((p.namespace + "/" + p.name).casefold())
                grp = comp.get("group")
                if isinstance(grp, str) and grp:
                    candidates.add((grp + "/" + p.name).casefold())
                if name.casefold() not in candidates:
                    ctx.add("comp-purl-name-mismatch",
                            f"purl 이름 {p.name} ≠ component.name {name}", path + ".purl",
                            target=str(name))
    cpe = comp.get("cpe")
    if isinstance(cpe, str) and cpe:
        ok, why = check_cpe(cpe)
        if not ok:
            ctx.add("comp-cpe-invalid", f"cpe {cpe!r}: {why}", path + ".cpe", target=str(name or ""))
    swid = comp.get("swid")
    if isinstance(swid, dict):
        if not swid.get("tagId"):
            ctx.add("comp-swid-invalid", "swid 에 tagId 가 없다", path + ".swid",
                    target=str(name or ""))
    elif swid is not None and not isinstance(swid, dict):
        ctx.add("comp-swid-invalid", "swid 가 객체가 아니다", path + ".swid")
    has_id = any(comp.get(k) for k in ("purl", "cpe", "swid", "omniborId", "swhid"))
    if not has_id:
        ctx.add("comp-no-identifier", f"{name or '(이름 없음)'} 에 식별자가 없다(purl·cpe·swid·omniborId·swhid)",
                path, target=str(name or ""))
    scope = comp.get("scope")
    if scope is not None and scope not in SCOPES:
        ctx.add("comp-scope-unknown", f"scope {scope!r} 가 required·optional·excluded 밖이다",
                path + ".scope", target=str(name or ""))
    ext = comp.get("externalReferences")
    if isinstance(ext, list):
        seen_ext: set[tuple[str, str]] = set()
        for i, e in enumerate(ext):
            if not isinstance(e, dict):
                continue
            etype = e.get("type")
            allowed_ext = EXTREF_TYPES_BY_VERSION.get(ctx.spec, EXTREF_TYPES)
            if etype is not None and etype not in allowed_ext:
                ctx.add("comp-extref-type-unknown",
                        f"externalReference.type {etype!r} 가 specVersion {ctx.spec or '?'} 의 enum 밖이다",
                        f"{path}.externalReferences[{i}].type", target=str(name or ""))
            url = e.get("url")
            if isinstance(url, str) and url:
                try:
                    parts = urlsplit(url)
                except ValueError:
                    parts = None
                bad_url = False
                if parts is None or not parts.scheme or any(ch.isspace() for ch in url):
                    bad_url = True
                elif parts.scheme.lower() in ("http", "https", "ftp", "ftps", "ssh", "git") and not parts.netloc:
                    bad_url = True
                elif parts.scheme.lower() == "mailto" and not parts.path:
                    bad_url = True
                if bad_url:
                    ctx.add("comp-extref-url-invalid", f"externalReference.url {url!r} 이 절대 주소가 아니다",
                            f"{path}.externalReferences[{i}].url", target=str(name or ""))
                if parts is not None and _url_has_credentials(parts):
                    ctx.add("comp-extref-url-credentials",
                            f"externalReference.url 에 계정·비밀이 들어 있다: {url.split('@')[0].split('//')[0]}//…@{parts.hostname or ''}",
                            f"{path}.externalReferences[{i}].url", target=str(name or ""))
            key = (str(etype), str(url))
            if key in seen_ext:
                ctx.add("comp-extref-duplicate", f"같은 externalReference {key} 가 두 번 있다",
                        f"{path}.externalReferences[{i}]", target=str(name or ""))
            seen_ext.add(key)
    props = comp.get("properties")
    if isinstance(props, list):
        seen_p: set[str] = set()
        for i, pr in enumerate(props):
            pp = f"{path}.properties[{i}]"
            if not isinstance(pr, dict):
                ctx.add("comp-property-invalid", "property 가 객체가 아니다", pp, target=str(name or ""))
                continue
            if not isinstance(pr.get("name"), str) or not pr.get("name"):
                ctx.add("comp-property-invalid", "property 에 name 이 없다", pp, target=str(name or ""))
            extra = set(pr) - {"name", "value"}
            if extra:
                ctx.add("comp-property-invalid", f"property 에 모르는 키 {sorted(extra)}", pp,
                        target=str(name or ""))
            if isinstance(pr.get("name"), str):
                if pr["name"] in seen_p:
                    ctx.add("comp-property-dup", f"property {pr['name']!r} 가 두 번 있다",
                            pp, target=str(name or ""))
                seen_p.add(pr["name"])
    pedigree = comp.get("pedigree")
    if isinstance(pedigree, dict):
        for i, patch in enumerate(pedigree.get("patches") or []):
            if not isinstance(patch, dict):
                continue
            if patch.get("type") not in PATCH_TYPES:
                ctx.add("comp-pedigree-type-unknown",
                        f"patch type {patch.get('type')!r} 가 사양 밖이다",
                        f"{path}.pedigree.patches[{i}].type", target=str(name or ""))
            for j, res in enumerate(patch.get("resolves") or []):
                if isinstance(res, dict) and res.get("type") is not None and res.get("type") not in ISSUE_TYPES:
                    ctx.add("comp-pedigree-type-unknown",
                            f"issue type {res.get('type')!r} 가 사양 밖이다",
                            f"{path}.pedigree.patches[{i}].resolves[{j}].type", target=str(name or ""))
        for i, issue in enumerate(pedigree.get("issues") or []):
            if isinstance(issue, dict) and issue.get("type") not in ISSUE_TYPES:
                ctx.add("comp-pedigree-type-unknown",
                        f"issue type {issue.get('type')!r} 가 사양 밖이다",
                        f"{path}.pedigree.issues[{i}].type", target=str(name or ""))


def _lint_comp_duplicates(ctx: _Ctx, items: list[tuple[str, dict]]):
    """같은 목록 안의 같은 신원 컴포넌트를 찾는다 (metadata.component 는 혼자이므로 제외)."""
    seen: dict[tuple[str, str], str] = {}
    for path, comp in items:
        if path == "metadata.component":
            continue
        purl = comp.get("purl")
        if isinstance(purl, str) and purl:
            key = ("purl", purl.lower())
            label = purl
        else:
            nm = comp.get("name")
            ver = comp.get("version")
            key = ("name", f"{nm}@{ver}" if ver else str(nm))
            label = key[1]
        # 목록별 범위: 경로에서 마지막 [i] 를 뗀 것
        scope = path.rsplit("[", 1)[0]
        full_key = (scope, key[1])
        if full_key in seen:
            ctx.add("comp-duplicate",
                    f"{label} 가 같은 목록에 두 번 있다 ({seen[full_key]} 와 {path})", path, target=label)
        else:
            seen[full_key] = path


# ---------------------------------------------------------------- lic


def _lint_licenses(ctx: _Ctx, path: str, comp: dict):
    name = str(comp.get("name") or "")
    lic_field = comp.get("licenses")
    if lic_field is None:
        ctx.add("lic-missing", f"{name or '(이름 없음)'} 에 licenses 가 없다", path + ".licenses",
                target=name)
        return
    _lint_license_choice(ctx, path + ".licenses", lic_field, name)


def _lint_license_choice(ctx: _Ctx, path: str, lic_field, name: str):
    """licenses 배열(또는 metadata.licenses) 하나를 검사한다."""
    if not isinstance(lic_field, list):
        ctx.add("lic-entry-invalid", "licenses 가 배열이 아니다", path, target=name)
        return
    if not lic_field:
        ctx.add("lic-missing", f"{name or '(이름 없음)'} 에 licenses 가 비어 있다", path,
                target=name)
        return
    expr_entries = 0
    lic_entries = 0
    for i, entry in enumerate(lic_field):
        ep = f"{path}[{i}]"
        if not isinstance(entry, dict):
            ctx.add("lic-entry-invalid", "licenses 항목이 객체가 아니다", ep, target=name)
            continue
        has_expr = "expression" in entry
        has_lic = "license" in entry
        if has_expr and has_lic:
            ctx.add("lic-entry-invalid", "한 항목에 expression 과 license 가 둘 다 있다", ep,
                    target=name)
            continue
        if not has_expr and not has_lic:
            ctx.add("lic-entry-invalid", "licenses 항목에 license 도 expression 도 없다", ep,
                    target=name)
            continue
        if has_expr:
            expr_entries += 1
            expr = entry.get("expression")
            if not isinstance(expr, str) or not expr.strip():
                ctx.add("lic-expression-invalid", "expression 이 비었다", ep + ".expression",
                        target=name)
                continue
            res = parse_expression(expr)
            if not res.valid:
                ctx.add("lic-expression-invalid", f"{expr!r}: {res.error}", ep + ".expression",
                        target=name)
                continue
            for uid in res.unknown_ids:
                ctx.add("lic-expression-unknown-id", f"{expr!r} 의 id {uid!r} 가 SPDX 목록에 없다",
                        ep + ".expression", target=name)
            for dep in res.deprecated:
                ctx.add("lic-expression-deprecated",
                        f"{expr!r} 에 폐기된 id {dep!r} — 교체표 있음", ep + ".expression",
                        target=name)
            for exc in res.unknown_exceptions:
                ctx.add("lic-expression-exception-unknown",
                        f"{expr!r} 의 예외 {exc!r} 가 SPDX 예외 목록에 없다", ep + ".expression",
                        target=name)
            if res.mixed_ops_unparenthesized:
                ctx.add("lic-expression-mixed-ops",
                        f"{expr!r} 가 AND 와 OR 을 괄호 없이 섞었다", ep + ".expression", target=name)
            if res.noassertion:
                ctx.add("lic-noassertion", f"{expr!r} — 라이선스를 확인하지 않았다", ep + ".expression",
                        target=name)
            classes = res.required_classes
            if "network-copyleft" in classes:
                ctx.add("lic-copyleft-network", f"{expr!r} — 네트워크 카피레프트", ep + ".expression",
                        target=name)
            elif "strong-copyleft" in classes:
                ctx.add("lic-copyleft-strong", f"{expr!r} — 강한 카피레프트", ep + ".expression",
                        target=name)
        else:
            lic_entries += 1
            lic = entry.get("license")
            if not isinstance(lic, dict):
                ctx.add("lic-entry-invalid", "license 가 객체가 아니다", ep + ".license", target=name)
                continue
            lid = lic.get("id")
            lname = lic.get("name")
            if lid is not None and lname is not None:
                ctx.add("lic-both-id-and-name", f"license 에 id {lid!r} 와 name {lname!r} 이 둘 다 있다",
                        ep + ".license", target=name)
            elif lid is None and lname is None:
                ctx.add("lic-neither-id-nor-name", "license 에 id 도 name 도 없다", ep + ".license",
                        target=name)
            if isinstance(lid, str):
                _check_license_id(ctx, ep + ".license.id", lid, name)
            elif lid is not None:
                ctx.add("lic-id-unknown", f"license.id 가 문자열이 아니다: {lid!r}", ep + ".license.id",
                        target=name)
            if isinstance(lname, str):
                if len(lname) > 256:
                    ctx.add("lic-name-too-long", f"license.name 이 {len(lname)}자(>256)", ep + ".license.name",
                            target=name)
                if lid is None:
                    ctx.add("lic-name-only", f"SPDX id 없이 이름만: {lname[:60]!r}", ep + ".license.name",
                            target=name)
            elif lname is not None:
                ctx.add("lic-entry-invalid", "license.name 이 문자열이 아니다", ep + ".license.name",
                        target=name)
            text = lic.get("text")
            if isinstance(text, dict) and "encoding" in text and text.get("encoding") != "base64":
                ctx.add("lic-text-encoding",
                        f"license.text.encoding {text.get('encoding')!r} — 사양은 base64 만",
                        ep + ".license.text.encoding", target=name)
    if ctx.spec != "1.7":
        # 1.7 은 라이선스 선택을 통합 배열로 바꿔 섞기·여러 expression 이 허용된다 (version-diff)
        if expr_entries > 1:
            ctx.add("lic-expression-multiple", f"expression 항목이 {expr_entries}개 — 1.6 이하는 1개만",
                    path, target=name)
        if expr_entries and lic_entries:
            ctx.add("lic-expression-mixed", "expression 과 license 목록을 섞었다 — 1.6 이하는 한쪽만",
                    path, target=name)
    if lic_entries > 1 and not expr_entries:
        ctx.add("lic-multiple-choices", f"license 항목이 {lic_entries}개 — AND/OR 를 expression 으로 적어야 한다",
                path, target=name)


def _check_license_id(ctx: _Ctx, path: str, lid: str, name: str):
    if lid in ("NOASSERTION", "NONE"):
        ctx.add("lic-noassertion", f"license.id {lid!r} — 라이선스를 확인하지 않았다", path, target=name)
        return
    if lid in LICENSE_IDS:
        if LICENSE_IDS[lid]:
            ctx.add("lic-id-deprecated", f"license.id {lid!r} 는 폐기된 id", path, target=name)
        _copyleft_warn(ctx, path, lid, classify_license(lid), name)
        return
    if lid.endswith("+"):
        base = lid[:-1]
        if base in LICENSE_IDS:
            ctx.add("lic-id-plus", f"license.id {lid!r} 에 '+' 가 붙어 있다 — SPDX id 가 아니다", path,
                    target=name)
            _copyleft_warn(ctx, path, lid, classify_license(base), name)
            return
    low = lid.lower()
    for canon in LICENSE_IDS:
        if canon.lower() == low:
            ctx.add("lic-id-case", f"license.id {lid!r} — SPDX 정본은 {canon!r}", path, target=name)
            if LICENSE_IDS[canon]:
                ctx.add("lic-id-deprecated", f"license.id {canon!r} 는 폐기된 id", path, target=name)
            _copyleft_warn(ctx, path, canon, classify_license(canon), name)
            return
    ctx.add("lic-id-unknown", f"license.id {lid!r} 가 SPDX 라이선스 목록에 없다", path, target=name)


def _copyleft_warn(ctx: _Ctx, path: str, lid: str, cls: str, name: str):
    if cls == "network-copyleft":
        ctx.add("lic-copyleft-network", f"{lid} — 네트워크로 제공만 해도 소스 공개 의무", path, target=name)
    elif cls == "strong-copyleft":
        ctx.add("lic-copyleft-strong", f"{lid} — 강한 카피레프트(소스 제공 의무)", path, target=name)


# ---------------------------------------------------------------- hash


def _lint_hashes(ctx: _Ctx, path: str, comp: dict):
    name = str(comp.get("name") or "")
    hashes = comp.get("hashes")
    if hashes is None or (isinstance(hashes, list) and not hashes):
        ctx.add("hash-missing", f"{name or '(이름 없음)'} 에 해시가 없다", path + ".hashes", target=name)
        return
    if not isinstance(hashes, list):
        ctx.add("hash-alg-unknown", "hashes 가 배열이 아니다", path + ".hashes", target=name)
        return
    allowed = cdx_allowed(ctx.spec)
    seen_alg: set[str] = set()
    for i, h in enumerate(hashes):
        hp = f"{path}.hashes[{i}]"
        if not isinstance(h, dict):
            ctx.add("hash-alg-unknown", "해시 항목이 객체가 아니다", hp, target=name)
            continue
        alg = h.get("alg")
        content = h.get("content")
        if not isinstance(alg, str) or not alg:
            ctx.add("hash-alg-unknown", "alg 가 없다", hp + ".alg", target=name)
            continue
        norm = normalize_alg(alg)
        if norm is None:
            ctx.add("hash-alg-unknown", f"alg {alg!r} 가 사양 enum 밖이다", hp + ".alg", target=name)
            continue
        if norm != alg:
            ctx.add("hash-alg-case", f"alg {alg!r} — 정본은 {norm!r}", hp + ".alg", target=name)
        if norm not in allowed:
            ctx.add("hash-alg-not-in-spec",
                    f"alg {norm!r} 는 specVersion {ctx.spec} 의 enum 에 없다", hp + ".alg", target=name)
        if norm in CDX_WEAK:
            ctx.add("hash-alg-weak", f"{norm} — 충돌 공격이 알려진 오래된 해시", hp + ".alg", target=name)
        if norm in seen_alg:
            ctx.add("hash-duplicate-alg", f"alg {norm} 가 두 번 있다", hp + ".alg", target=name)
        seen_alg.add(norm)
        expected = allowed.get(norm)
        if not isinstance(content, str) or content == "":
            ctx.add("hash-content-missing", f"{norm} 해시 값이 없다", hp + ".content", target=name)
            continue
        problem, why = hex_problem(content, expected or 0)
        if problem == "nonhex":
            ctx.add("hash-content-nonhex", f"{norm} 해시 값에 16진수가 아닌 글자가 있다: {content[:20]!r}",
                    hp + ".content", target=name)
        elif problem == "length" and expected:
            ctx.add("hash-content-length", f"{norm} 해시가 {why}", hp + ".content", target=name)
        elif problem == "ok":
            if any(c in "ABCDEF" for c in content):
                ctx.add("hash-content-case", f"{norm} 해시 값이 대문자 16진수다", hp + ".content",
                        target=name)


# ---------------------------------------------------------------- dep


def _known_refs(ctx: _Ctx, items: list[tuple[str, dict]]) -> dict[str, list[str]]:
    known: dict[str, list[str]] = {}
    for _, comp in items:
        ref = comp.get("bom-ref")
        if not isinstance(ref, str) or not ref:
            continue
        aliases = []
        purl = comp.get("purl")
        if isinstance(purl, str) and purl:
            aliases.append(purl)
        nm = comp.get("name")
        ver = comp.get("version")
        if isinstance(nm, str) and nm:
            aliases.append(f"{nm}@{ver}" if ver else nm)
        known.setdefault(ref, [])
        known[ref].extend(a for a in aliases if a not in known[ref])
    services = ctx.data.get("services")
    if isinstance(services, list):
        for svc in services:
            if isinstance(svc, dict) and isinstance(svc.get("bom-ref"), str) and svc["bom-ref"]:
                nm = svc.get("name")
                known.setdefault(svc["bom-ref"], [])
                if isinstance(nm, str) and nm and nm not in known[svc["bom-ref"]]:
                    known[svc["bom-ref"]].append(nm)
    return known


def _lint_deps(ctx: _Ctx, items: list[tuple[str, dict]], root: str | None,
               components_exist: bool) -> graph_mod.GraphReport:
    deps = ctx.data.get("dependencies")
    known = _known_refs(ctx, items)
    rep = graph_mod.analyze(known, deps if isinstance(deps, list) else [], root)
    for i in rep.missing_ref_entries:
        ctx.add("dep-ref-missing", f"dependencies[{i}] 에 ref 가 없다", f"dependencies[{i}]")
    for i, ref in rep.unknown_refs:
        ctx.add("dep-ref-unknown", f"dependencies[{i}].ref {ref!r} 가 아무 bom-ref 도 아니다",
                f"dependencies[{i}].ref", target=ref)
    for i, ref, alias, resolved in rep.alias_refs:
        ctx.add("dep-alias-ref", f"dependencies[{i}].ref 가 purl·이름 {ref!r} — bom-ref {resolved!r} 로",
                f"dependencies[{i}].ref", target=ref)
    for i, ref, target in rep.dangling:
        ctx.add("dep-dangling", f"{ref!r} 의 dependsOn {target!r} 가 아무 bom-ref 도 아니다",
                f"dependencies[{i}].dependsOn", target=target)
    for i, ref, target, resolved in rep.dangling_alias:
        ctx.add("dep-alias-ref",
                f"{ref!r} 의 dependsOn 이 purl·이름 {target!r} — bom-ref {resolved!r} 로",
                f"dependencies[{i}].dependsOn", target=target)
    for ref in rep.self_loops:
        ctx.add("dep-self-loop", f"{ref!r} 가 자기 자신에 의존한다", "dependencies", target=ref)
    for ref, target in rep.duplicate_edges:
        ctx.add("dep-duplicate-edge", f"{ref!r} 의 dependsOn 에 {target!r} 가 두 번 있다",
                "dependencies", target=ref)
    for ref in rep.duplicate_entries:
        ctx.add("dep-duplicate-entry", f"ref {ref!r} 의 dependencies 항목이 두 번 있다",
                "dependencies", target=ref)
    for cycle in rep.cycles:
        ctx.add("dep-cycle", "순환: " + " → ".join(cycle), "dependencies", target=cycle[0])
    if deps:
        for ref in rep.unlisted:
            ctx.add("dep-unlisted-component", f"{ref!r} 가 dependencies 어디에도 없다", "dependencies",
                    target=ref)
        if root and rep.root_missing:
            ctx.add("dep-no-root", f"metadata.component bom-ref {root!r} 가 dependencies 에 없다",
                    "dependencies", target=root)
        for ref in rep.unreachable:
            ctx.add("dep-unreachable", f"{ref!r} 는 뿌리 {root!r} 에서 닿지 않는다", "dependencies",
                    target=ref)
    elif components_exist:
        ctx.add("dep-graph-empty", "컴포넌트가 있는데 dependencies 가 없다 — 그래프가 없다", "dependencies")
    for ref, p in rep.provides_unknown:
        ctx.add("dep-provides-unknown", f"{ref!r} 의 provides {p!r} 가 아무 bom-ref 도 아니다",
                "dependencies", target=ref)
    if rep.max_depth > 12:
        ctx.add("dep-deep-chain", f"가장 긴 의존 사슬이 {rep.max_depth}단", "dependencies")
    return rep


# ---------------------------------------------------------------- vex


def _lint_vex(ctx: _Ctx, known: set[str]):
    vulns = ctx.data.get("vulnerabilities")
    if not isinstance(vulns, list):
        return
    seen_ids: set[str] = set()
    for i, v in enumerate(vulns):
        vp = f"vulnerabilities[{i}]"
        if not isinstance(v, dict):
            continue
        vid = v.get("id")
        if not isinstance(vid, str) or not vid:
            ctx.add("vex-id-missing", "vulnerability 에 id 가 없다", vp + ".id")
            vid_label = ""
        else:
            vid_label = vid
            if vid in seen_ids:
                ctx.add("vex-duplicate-id", f"취약점 {vid} 가 두 번 있다", vp + ".id", target=vid)
            seen_ids.add(vid)
        affects = v.get("affects")
        if not isinstance(affects, list) or not affects:
            ctx.add("vex-affects-missing", f"{vid_label or vp} 에 affects 가 없다", vp + ".affects",
                    target=vid_label)
        else:
            for j, aff in enumerate(affects):
                if not isinstance(aff, dict):
                    continue
                ref = aff.get("ref")
                if not isinstance(ref, str) or not ref:
                    ctx.add("vex-affects-ref-unknown", "affects.ref 가 없다",
                            f"{vp}.affects[{j}].ref", target=vid_label)
                elif ref not in known and not graph_mod.is_bom_link(ref):
                    ctx.add("vex-affects-ref-unknown",
                            f"affects.ref {ref!r} 가 아무 bom-ref 도 아니다",
                            f"{vp}.affects[{j}].ref", target=vid_label)
        analysis = v.get("analysis")
        if not isinstance(analysis, dict) or not analysis.get("state"):
            ctx.add("vex-analysis-missing", f"{vid_label or vp} 에 analysis.state 가 없다",
                    vp + ".analysis", target=vid_label)
        else:
            state = analysis.get("state")
            if state not in VEX_STATES:
                ctx.add("vex-analysis-state-unknown", f"analysis.state {state!r} 가 사양 밖이다",
                        vp + ".analysis.state", target=vid_label)
            just = analysis.get("justification")
            if just is not None and just not in VEX_JUSTIFICATIONS:
                ctx.add("vex-justification-unknown", f"justification {just!r} 가 사양 밖이다",
                        vp + ".analysis.justification", target=vid_label)
            if state == "not_affected" and not just:
                ctx.add("vex-justification-missing", f"{vid_label} not_affected 인데 justification 이 없다",
                        vp + ".analysis", target=vid_label)
        ratings = v.get("ratings")
        if isinstance(ratings, list):
            for j, r in enumerate(ratings):
                if not isinstance(r, dict):
                    continue
                method = r.get("method")
                vector = r.get("vector")
                if method is not None and method not in VEX_RATING_METHODS:
                    ctx.add("vex-rating-method-unknown", f"rating.method {method!r} 가 사양 밖이다",
                            f"{vp}.ratings[{j}].method", target=vid_label)
                if isinstance(vector, str) and vector and method in VEX_RATING_METHODS:
                    if not _vector_matches(method, vector):
                        ctx.add("vex-rating-vector-invalid",
                                f"{method} vector {vector[:40]!r} 형식이 맞지 않는다",
                                f"{vp}.ratings[{j}].vector", target=vid_label)
        if "source" not in v:
            ctx.add("vex-source-missing", f"{vid_label or vp} 에 source 가 없다", vp + ".source",
                    target=vid_label)


def _vector_matches(method: str, vector: str) -> bool:
    v = vector.strip()
    if method == "CVSSv3":
        return v.startswith("CVSS:3.0/") and "AV:" in v and "/AC:" in v
    if method == "CVSSv31":
        return v.startswith("CVSS:3.1/") and "AV:" in v and "/AC:" in v
    if method == "CVSSv4":
        return v.startswith("CVSS:4.0/") and "AV:" in v
    if method == "CVSSv2":
        return not v.startswith("CVSS:") and v.startswith("AV:") and "AC:" in v
    return True


# ---------------------------------------------------------------- complete


def _lint_complete(ctx: _Ctx, items: list[tuple[str, dict]]):
    comps = ctx.data.get("components")
    services = ctx.data.get("services")
    has_comps = isinstance(comps, list) and len(comps) > 0
    has_svcs = isinstance(services, list) and len(services) > 0
    if not has_comps and not has_svcs:
        ctx.add("complete-empty-components", "components 도 services 도 없다", "$")
    comps_field = ctx.data.get("compositions")
    if has_comps and not comps_field:
        ctx.add("complete-no-compositions", "compositions 가 없다 — 목록이 완전한지 말하지 않았다", "$")
    if isinstance(comps_field, list):
        for i, c in enumerate(comps_field):
            if not isinstance(c, dict):
                continue
            agg = c.get("aggregate", "not_specified")
            if agg not in AGGREGATES:
                ctx.add("complete-aggregate-unknown", f"aggregate {agg!r} 가 사양 밖이다",
                        f"compositions[{i}].aggregate")
            elif agg != "complete":
                ctx.add("complete-aggregate-incomplete", f"composition 이 {agg} — 목록이 완전하지 않다",
                        f"compositions[{i}].aggregate")
    for path, comp in items:
        if path == "metadata.component":
            continue
        nm = str(comp.get("name") or "")
        if not comp.get("supplier"):
            ctx.add("complete-supplier-missing", f"{nm or '(이름 없음)'} 에 supplier 가 없다", path,
                    target=nm)
        authors = comp.get("authors") or comp.get("author")
        if not authors:
            ctx.add("complete-author-missing", f"{nm or '(이름 없음)'} 에 author·authors 가 없다", path,
                    target=nm)
    if isinstance(services, list):
        for i, svc in enumerate(services):
            if not isinstance(svc, dict):
                continue
            if not svc.get("endpoints"):
                ctx.add("complete-service-no-endpoints",
                        f"service {svc.get('name') or i!r} 에 endpoints 가 없다", f"services[{i}]")
            for j, dat in enumerate(svc.get("data") or []):
                if not isinstance(dat, dict):
                    continue
                flow = dat.get("flow")
                if flow not in DATA_FLOWS or not isinstance(dat.get("classification"), str) or not dat.get("classification"):
                    ctx.add("svc-data-flow-unknown",
                            f"service.data flow {flow!r}·classification {dat.get('classification')!r} 가 사양 밖이다",
                            f"services[{i}].data[{j}]")


# ---------------------------------------------------------------- 입구


def lint_cyclonedx(doc: SbomDoc) -> list[Finding]:
    ctx = _Ctx(doc)
    for path, key in doc.duplicates:
        ctx.add("doc-duplicate-key", f"같은 객체에 키 {key!r} 가 두 번 있다 — 뒤 값이 앞 값을 덮는다", path)
    _lint_doc(ctx)
    meta = _lint_meta(ctx)
    if isinstance(meta, dict) and isinstance(meta.get("licenses"), list):
        _lint_license_choice(ctx, "metadata.licenses", meta["licenses"], "metadata.licenses")
    items = _component_items(ctx)
    for path, comp in items:
        _lint_component(ctx, path, comp)
        if path != "metadata.component":
            _lint_hashes(ctx, path, comp)
        if path != "metadata.component":
            _lint_licenses(ctx, path, comp)
        else:
            if comp.get("licenses") is not None:
                _lint_licenses(ctx, path, comp)
    _lint_comp_duplicates(ctx, items)
    # bom-ref 중복 — 같은 BOM 안에서
    ref_paths: dict[str, list[str]] = {}
    for path, comp in items:
        ref = comp.get("bom-ref")
        if isinstance(ref, str) and ref:
            ref_paths.setdefault(ref, []).append(path)
    svcs = ctx.data.get("services")
    if isinstance(svcs, list):
        for i, svc in enumerate(svcs):
            if isinstance(svc, dict) and isinstance(svc.get("bom-ref"), str) and svc["bom-ref"]:
                ref_paths.setdefault(svc["bom-ref"], []).append(f"services[{i}]")
    for ref, paths in ref_paths.items():
        if len(paths) > 1:
            ctx.add("comp-bomref-duplicate", f"bom-ref {ref!r} 가 {len(paths)}곳에 있다: {', '.join(paths)}",
                    paths[1], target=ref)
    root = None
    if isinstance(meta, dict) and isinstance(meta.get("component"), dict):
        r = meta["component"].get("bom-ref")
        if isinstance(r, str) and r:
            root = r
    _lint_deps(ctx, items, root, bool(items and any(p != "metadata.component" for p, _ in items)))
    known = set(_known_refs(ctx, items))
    _lint_vex(ctx, known)
    _lint_complete(ctx, items)
    return ctx.out
