"""체인 분석 — 번들 안의 순서·발급자 연결·서명·신뢰 저장소까지의 경로.

번들(서버가 보내는 인증서들)과 신뢰 저장소(루트)를 나눠 읽고, 리프에서 시작해
"누가 누구를 서명했는지" 를 이름·AKI/SKI·실제 서명 검증으로 확인하며 위로 올라간다.
끝까지 올라가지 못하면 어디서 끊겼는지(누구의 발급자를 찾지 못했는지)를 남긴다.
"""

from __future__ import annotations

import ssl
from dataclasses import dataclass, field
from pathlib import Path

from .crypto import verify_signature
from .pem import parse_pem
from .x509 import Cert, parse_certificate, same_name


@dataclass
class Link:
    child: int
    issuer: int | None           # 번들 안 발급자 인덱스 (store 면 None)
    source: str | None           # "bundle" · "store" · None
    name_match: bool
    signature_ok: bool | None
    reason: str
    aki_match: bool | None = None
    issuer_subject: str = ""


@dataclass
class ChainAnalysis:
    leaf: int | None = None
    path: list[int] = field(default_factory=list)
    links: list[Link] = field(default_factory=list)
    roles: list[str] = field(default_factory=list)
    extra: list[int] = field(default_factory=list)
    duplicates: list[int] = field(default_factory=list)
    trusted: bool = False
    anchor_kind: str | None = None      # "store" | "bundle-self-signed" | None
    anchor_subject: str | None = None
    anchor_fp: str | None = None
    anchor_root_index: int | None = None
    missing: dict | None = None
    loops: bool = False
    multiple_leaves: list[int] = field(default_factory=list)
    self_signed_indices: list[int] = field(default_factory=list)
    signature_invalid: list[int] = field(default_factory=list)
    uncheckable: list[int] = field(default_factory=list)
    constraints: list[dict] = field(default_factory=list)
    roots_used: int = 0

    def role_of(self, index: int) -> str:
        return self.roles[index] if 0 <= index < len(self.roles) else "extra"


def load_roots(data: bytes | str, strict: bool = True) -> list[Cert]:
    """루트 저장소 PEM/DER → Cert 목록."""
    doc = parse_pem(data)
    roots: list[Cert] = []
    blocks = doc.cert_blocks() if doc.blocks else []
    if not blocks and doc.der_candidate is not None:
        roots.append(parse_certificate(doc.der_candidate, 0))
        return roots
    for block in blocks:
        if block.der is None:
            if strict:
                raise ValueError(f"루트 저장소의 인증서 블록을 읽지 못했습니다: {block.error}")
            continue
        try:
            roots.append(parse_certificate(block.der, len(roots)))
        except Exception as exc:
            if strict:
                raise ValueError(f"루트 저장소의 인증서를 읽지 못했습니다: {exc}") from exc
    if strict and not roots:
        raise ValueError("루트 저장소에서 읽을 수 있는 CERTIFICATE 블록이 없습니다")
    return roots


SYSTEM_BUNDLES = (
    "/etc/ssl/certs/ca-certificates.crt",
    "/etc/pki/tls/certs/ca-bundle.crt",
    "/etc/ssl/cert.pem",
    "/usr/local/etc/openssl/cert.pem",
)


def trust_store_path(spec: str) -> Path:
    spec = (spec or "").strip()
    if spec == "certifi":
        try:
            import certifi  # type: ignore
        except ImportError as exc:  # pragma: no cover - 선택 의존성
            raise ValueError("certifi 가 설치되어 있지 않습니다 — `pip install certifi` 또는 루트 파일 경로를 주세요") from exc
        return Path(certifi.where())
    if spec == "system":
        paths = ssl.get_default_verify_paths()
        for candidate in (paths.cafile, paths.capath, *SYSTEM_BUNDLES):
            if candidate and Path(candidate).is_file():
                return Path(candidate)
        raise ValueError("시스템 루트 저장소 파일을 찾지 못했습니다")
    path = Path(spec).expanduser()
    if not path.exists():
        raise FileNotFoundError(f"신뢰 저장소를 찾지 못했습니다: {spec}")
    if path.is_dir():
        raise ValueError(f"{spec} 는 폴더입니다 — PEM 파일을 주세요")
    return path


def load_trust_store(spec: str) -> tuple[list[Cert], str]:
    """'certifi' · 'system' · 파일 경로 → (루트 목록, 표시 이름)."""
    path = trust_store_path(spec)
    roots = load_roots(path.read_bytes())
    return roots, path.name


def _candidates(certs: list[Cert], issuer_name) -> list[int]:
    return [i for i, c in enumerate(certs) if same_name(c.subject, issuer_name)]


def _root_match(cert: Cert, roots: list[Cert]) -> int | None:
    """저장소에서 이 인증서와 같은 루트(지문 일치, 또는 같은 이름+같은 공개키)를 찾는다."""
    for j, r in enumerate(roots):
        if r.fingerprint_sha256 == cert.fingerprint_sha256:
            return j
    for j, r in enumerate(roots):
        if same_name(r.subject, cert.subject) and r.spki.raw_key == cert.spki.raw_key:
            return j
    return None


def analyze_chain(certs: list[Cert], roots: list[Cert] | None = None) -> ChainAnalysis:
    roots = roots or []
    n = len(certs)
    out = ChainAnalysis(roles=["extra"] * n, roots_used=len(roots))

    # 같은 인증서가 두 번 들어 있으면 두 번째부터는 중복으로 표시한다.
    seen: dict[str, int] = {}
    dup_set: set[int] = set()
    for i, c in enumerate(certs):
        fp = c.fingerprint_sha256
        if fp in seen:
            out.duplicates.append(i)
            dup_set.add(i)
        else:
            seen[fp] = i

    self_sig: dict[int, tuple[bool | None, str]] = {}
    for i, c in enumerate(certs):
        if c.self_issued:
            res = verify_signature(c, c)
            self_sig[i] = res
            if res[0] is not False:
                out.self_signed_indices.append(i)

    def is_ca_candidate(i: int) -> bool:
        c = certs[i]
        if c.is_ca:
            return True
        if c.basic_constraints is None and c.self_issued and self_sig.get(i, (None,))[0] is not False:
            return True
        return False

    leaf_candidates = [i for i in range(n) if not is_ca_candidate(i) and not (i in out.self_signed_indices)
                       and i not in dup_set]
    if not leaf_candidates:
        leaf_candidates = [i for i in range(n) if not is_ca_candidate(i) and i not in dup_set]
    if leaf_candidates:
        out.leaf = leaf_candidates[0]
        out.multiple_leaves = leaf_candidates[1:]
    else:
        out.leaf = None
        out.roles = ["ca"] * n
        out.extra = []
        return out

    leaf = out.leaf
    path = [leaf]
    used = {leaf}
    current = leaf
    depth = 0
    while current is not None and depth < 16:
        depth += 1
        c = certs[current]
        # 이 인증서 자체가 저장소의 루트와 같다(지문 또는 이름+공개키) → 여기서 끝나도 신뢰한다.
        # 교차 서명된 루트(예: GTS Root R1 ← GlobalSign)가 번들에 와도 저장소의 같은 루트에서 멈춘다.
        root_match = _root_match(c, roots)
        if root_match is not None:
            out.trusted = True
            out.anchor_kind = "store"
            out.anchor_root_index = root_match
            out.anchor_subject = roots[root_match].subject.text()
            out.anchor_fp = roots[root_match].fingerprint_sha256
            break
        if c.self_issued and current not in out.self_signed_indices:
            sig_ok, reason = self_sig.get(current, verify_signature(c, c))
            out.links.append(Link(current, current, "bundle", True, sig_ok, reason,
                                  issuer_subject=c.issuer.text()))
            if sig_ok is False:
                out.signature_invalid.append(current)
            break
        if current in out.self_signed_indices:
            out.anchor_kind = "bundle-self-signed"
            out.anchor_subject = c.subject.text()
            out.anchor_fp = c.fingerprint_sha256
            break

        bundle_cands = [i for i in _candidates(certs, c.issuer) if i != current]
        root_cands = [j for j in _candidates(roots, c.issuer)]
        chosen_bundle: int | None = None
        chosen_reason = ""
        aki_match: bool | None = None
        last_ok: bool | None = None
        for i in bundle_cands:
            ok, reason = verify_signature(c, certs[i])
            last_ok = ok
            chosen_reason = reason
            if ok is True:
                chosen_bundle = i
                break
        if chosen_bundle is not None:
            issuer = certs[chosen_bundle]
            aki = (c.aki or {}).get("key_id")
            if aki and issuer.ski:
                aki_match = aki.lower() == issuer.ski.lower()
            out.links.append(Link(current, chosen_bundle, "bundle", True, True, chosen_reason,
                                  aki_match, issuer.subject.text()))
            if chosen_bundle in path:
                out.loops = True
                break
            path.append(chosen_bundle)
            used.add(chosen_bundle)
            current = chosen_bundle
            continue

        chosen_root: int | None = None
        for j in root_cands:
            ok, reason = verify_signature(c, roots[j])
            last_ok = ok
            chosen_reason = reason
            if ok is True:
                chosen_root = j
                break
        if chosen_root is not None:
            issuer = roots[chosen_root]
            aki = (c.aki or {}).get("key_id")
            if aki and issuer.ski:
                aki_match = aki.lower() == issuer.ski.lower()
            out.links.append(Link(current, None, "store", True, True, chosen_reason,
                                  aki_match, issuer.subject.text()))
            out.trusted = True
            out.anchor_kind = "store"
            out.anchor_root_index = chosen_root
            out.anchor_subject = issuer.subject.text()
            out.anchor_fp = issuer.fingerprint_sha256
            break

        if bundle_cands:
            cand = bundle_cands[0]
            if last_ok is None or chosen_root is not None:
                _, reason = verify_signature(c, certs[cand])
            else:
                reason = chosen_reason
            out.links.append(Link(current, cand, "bundle", True, last_ok, reason,
                                  issuer_subject=certs[cand].subject.text()))
            if last_ok is False:
                out.signature_invalid.append(current)
            elif last_ok is None:
                out.uncheckable.append(current)
            break
        if root_cands:
            if last_ok is None or chosen_bundle is not None:
                _, reason = verify_signature(c, roots[root_cands[0]])
            else:
                reason = chosen_reason
            out.links.append(Link(current, None, "store", True, last_ok, reason,
                                  issuer_subject=roots[root_cands[0]].subject.text()))
            if last_ok is False:
                out.signature_invalid.append(current)
            break
        out.missing = {
            "issuer": c.issuer.text(),
            "aki": (c.aki or {}).get("key_id"),
            "from_index": current,
            "from_subject": c.subject.text(),
        }
        break

    # ---- 역할과 제약 -------------------------------------------------------
    out.path = path
    roles = ["extra"] * n
    for k, idx in enumerate(path):
        if k == 0:
            roles[idx] = "leaf"
        elif idx in out.self_signed_indices:
            roles[idx] = "root"
        else:
            roles[idx] = "intermediate"
    for idx in out.duplicates:
        roles[idx] = "duplicate"
    for i, r in enumerate(roles):
        if i in out.self_signed_indices and i not in path:
            roles[i] = "root"
    out.roles = roles

    # 경로 위 CA 제약 — 아래에 몇 개의 CA 가 있는지 세어 pathLenConstraint 와 맞춘다.
    for pos, idx in enumerate(path[1:], start=1):
        issuer = certs[idx]
        bc = issuer.basic_constraints
        if bc is None:
            out.constraints.append({"kind": "bc-missing", "index": idx})
        else:
            if not bc.ca:
                out.constraints.append({"kind": "ca-false", "index": idx})
            if bc.path_len is not None:
                below = sum(1 for j in path[1:pos] if is_ca_candidate(j))
                if below > bc.path_len:
                    out.constraints.append({"kind": "pathlen", "index": idx, "path_len": bc.path_len,
                                            "below": below})
        ku = issuer.key_usage
        if ku is not None and "keyCertSign" not in ku:
            out.constraints.append({"kind": "no-certsign", "index": idx})
        eku = issuer.eku
        if eku is not None and "1.3.6.1.5.5.7.3.1" not in eku and "2.5.29.37.0" not in eku:
            out.constraints.append({"kind": "ca-eku", "index": idx, "eku": eku})
    out.extra = [i for i in range(n) if roles[i] == "extra"]
    return out
