"""고치기 — discovery 문서와 JWKS 의 자동 수정본을 **새 파일에만** 쓰고, 다시 읽어 채점한다.

원본은 건드리지 않는다(이미 있는 파일은 FileExistsError). 토큰은 서명을 다시 만들 수 없으니
고치지 않는다 — 토큰은 발급자 몫이다.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

from . import audit as audit_mod
from . import jwtcodec as J
from . import model as M
from . import oidc as O
from .audit import JWE_ALGS
from .rules import RULES

ALLOWED_SUFFIXES = (".json",)
FIXABLE_DISCOVERY = frozenset({
    "disc-pkce-plain", "disc-pkce-foreign-values", "disc-response-implicit", "disc-grant-types-missing",
    "disc-grant-implicit", "disc-grant-password", "disc-idtoken-alg-none", "disc-idtoken-alg-hs",
    "disc-idtoken-alg-unknown", "disc-scopes-no-openid", "disc-jwks-uri-not-https",
    "disc-authz-endpoint-not-https", "disc-token-endpoint-not-https", "disc-userinfo-endpoint-not-https",
    "disc-registration-endpoint-not-https", "disc-introspection-not-https", "disc-revocation-not-https",
    "disc-end-session-not-https", "disc-frontchannel-not-https", "disc-other-endpoint-not-https",
})
FIXABLE_JWKS = frozenset({
    "jwks-private-material", "jwks-key-symmetric-public", "jwks-key-alg-unknown",
    "jwks-key-alg-kty-mismatch",
})
HTTP_KEYS = (
    "jwks_uri", "authorization_endpoint", "token_endpoint", "userinfo_endpoint",
    "registration_endpoint", "introspection_endpoint", "revocation_endpoint",
    "end_session_endpoint", "frontchannel_logout_uri", "check_session_iframe",
    "pushed_authorization_request_endpoint", "device_authorization_endpoint",
    "backchannel_authentication_endpoint", "par_endpoint",
)


def _upgrade_https(url: str) -> str:
    if isinstance(url, str) and url.lower().startswith("http://"):
        parts = O.split_url(url)
        if parts and not O.is_localhost(parts.hostname):
            return "https://" + url[len("http://"):]
    return url


def fix_discovery_obj(obj) -> tuple[object, list[str], list[str]]:
    changes: list[str] = []
    skipped: list[str] = []
    if not isinstance(obj, dict):
        return obj, changes, ["discovery 가 JSON 객체가 아니라 고치지 않았다"]
    doc = copy.deepcopy(obj)

    # PKCE — S256 이 있을 때만 plain·다른 값을 뺀다 (S256 이 없으면 서버가 지원하는지 사람이 정한다)
    methods = doc.get("code_challenge_methods_supported")
    if isinstance(methods, list):
        has_s256 = "S256" in [str(m) for m in methods]
        if not has_s256:
            skipped.append("code_challenge_methods_supported 에 S256 이 없다 — 서버가 지원하는지 확인해야 더할 수 있다")
        else:
            cleaned = ["S256"] + [m for m in methods if m == "S256"][1:]
            removed = [m for m in methods if m not in ("S256",)]
            if removed:
                doc["code_challenge_methods_supported"] = cleaned
                changes.append(f"code_challenge_methods_supported: {removed} 제거 → ['S256']")
    elif methods is None:
        skipped.append("code_challenge_methods_supported 가 없다 — 서버가 PKCE S256 을 지원하는지 확인해야 더할 수 있다")

    # response_types — implicit/hybrid(token·id_token 포함) 제거
    rt = doc.get("response_types_supported")
    if isinstance(rt, list):
        kept = [x for x in rt if not any(p in ("token", "id_token") for p in str(x).split())]
        if len(kept) != len(rt):
            if kept:
                doc["response_types_supported"] = kept
                changes.append(f"response_types_supported: implicit 항목 제거 → {kept}")
            else:
                skipped.append("response_types_supported 에 code 가 없다 — 서버가 code 흐름을 지원하는지 확인해야 한다")

    # grant_types — 없으면 authorization_code 만, 있으면 implicit·password 제거
    if "grant_types_supported" not in doc:
        doc["grant_types_supported"] = ["authorization_code"]
        changes.append("grant_types_supported 없음(기본값에 implicit 포함) → ['authorization_code']")
    elif isinstance(doc.get("grant_types_supported"), list):
        grants = doc["grant_types_supported"]
        kept = [g for g in grants if g not in ("implicit", "password")]
        if len(kept) != len(grants):
            if kept:
                doc["grant_types_supported"] = kept
                changes.append(f"grant_types_supported: implicit/password 제거 → {kept}")
            else:
                skipped.append("grant_types_supported 에 authorization_code 가 없다")

    # id_token 서명 알고리즘 — none·HS*·모르는 이름 제거
    idt = doc.get("id_token_signing_alg_values_supported")
    if isinstance(idt, list):
        kept = [a for a in idt if isinstance(a, str) and a.lower() != "none"
                and not a.upper().startswith("HS") and a in J.JWS_ALGS]
        removed = [a for a in idt if a not in kept]
        if removed:
            if kept:
                doc["id_token_signing_alg_values_supported"] = kept
                changes.append(f"id_token_signing_alg_values_supported: {removed} 제거 → {kept}")
            else:
                skipped.append("id_token_signing_alg_values_supported 에 남는 비대칭 알고리즘이 없다 — 어떤 알고리즘을 켤지 사람이 정한다")

    # scopes — openid 추가
    scopes = doc.get("scopes_supported")
    if isinstance(scopes, list) and "openid" not in scopes:
        scopes.append("openid")
        changes.append("scopes_supported 에 openid 추가")

    # endpoint http → https (localhost 제외)
    for key in HTTP_KEYS:
        value = doc.get(key)
        if isinstance(value, str):
            upgraded = _upgrade_https(value)
            if upgraded != value:
                doc[key] = upgraded
                changes.append(f"{key}: http → https")

    if doc.get("issuer") and isinstance(doc.get("issuer"), str) and doc["issuer"].lower().startswith("http://") \
            and not O.is_localhost(O.split_url(doc["issuer"]).hostname if O.split_url(doc["issuer"]) else None):
        skipped.append("issuer 가 http 다 — issuer 를 바꾸면 토큰의 iss 와 달라진다(사람 몫)")
    return doc, changes, skipped


def fix_jwks_obj(obj) -> tuple[object, list[str], list[str]]:
    changes: list[str] = []
    skipped: list[str] = []
    if not isinstance(obj, dict) or not isinstance(obj.get("keys"), list):
        return obj, changes, ["JWKS 가 {keys:[…]} 가 아니라 고치지 않았다"]
    doc = copy.deepcopy(obj)
    new_keys = []
    for index, key in enumerate(doc["keys"]):
        if not isinstance(key, dict):
            new_keys.append(key)
            continue
        kty = key.get("kty")
        if kty == "oct":
            changes.append(f"#{index}: 대칭키(kty=oct) 제거 — 공개 JWKS 에 두면 비밀을 본 사람이 HS 토큰을 서명할 수 있다")
            continue
        removed = [m for m in ("d", "p", "q", "dp", "dq", "qi", "oth", "k") if m in key]
        if removed:
            for m in removed:
                key.pop(m, None)
            changes.append(f"#{index}: 개인키 재료 제거 ({', '.join(removed)}) — 이 키는 폐기·재발급해야 한다")
        alg = key.get("alg")
        if isinstance(alg, str):
            known = alg in J.JWS_ALGS or alg in JWE_ALGS
            want = J.ALG_KTY.get(alg)
            if not known or (want and kty in ("RSA", "EC", "OKP", "oct") and want != kty):
                key.pop("alg", None)
                changes.append(f"#{index}: alg={alg!r} 가 kty={kty} 와 맞지 않거나 모르는 이름 — alg 를 뺐다")
        new_keys.append(key)
    doc["keys"] = new_keys
    if not new_keys:
        skipped.append("남는 키가 없다 — JWKS 를 다시 받아야 한다")
    if any(isinstance(k, dict) and isinstance(k.get("kid"), str) for k in new_keys):
        kids = [k["kid"] for k in new_keys if isinstance(k, dict) and isinstance(k.get("kid"), str)]
        if len(kids) != len(set(kids)):
            skipped.append("같은 kid 가 두 번 있다 — 새 kid 를 사람이 정해야 한다")
    if any(isinstance(k, dict) and k.get("kty") == "RSA" and isinstance(k.get("n"), str) and
           len(k["n"]) and _rsa_bits(k["n"]) < 2048 for k in new_keys):
        skipped.append("2048비트 미만 RSA 키가 있다 — 새 키로 교체해야 한다")
    return doc, changes, skipped


def _rsa_bits(n_b64: str) -> int:
    try:
        return int.from_bytes(J.b64url_decode(n_b64.rstrip("=")), "big").bit_length()
    except ValueError:
        return 0


def detect_kind(text: str) -> str:
    stripped = text.strip()
    if stripped.lower().startswith("bearer "):
        stripped = stripped[7:].strip()
    if stripped.count(".") in (2, 4) and "\n" not in stripped:
        return "token"
    try:
        obj = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return "unknown"
    if isinstance(obj, dict):
        if "keys" in obj and "issuer" not in obj:
            return "jwks"
        if "issuer" in obj:
            return "discovery"
    return "discovery"


def fix_text(text: str, kind: str = "auto") -> dict:
    """텍스트 하나를 고쳐 새 텍스트를 돌려준다 (파일은 쓰지 않는다)."""
    if kind == "auto":
        kind = detect_kind(text)
    if kind == "token":
        raise ValueError("토큰은 서명을 다시 만들 수 없어 고치지 않는다 — 발급자에서 다시 받으세요")
    if kind not in ("discovery", "jwks"):
        raise ValueError(f"고칠 수 없는 종류: {kind}")
    obj, ok = M.parse_json_or_raw(text)
    if not ok:
        raise ValueError("JSON 이 아니라 고치지 못했다")
    if kind == "discovery":
        new_obj, changes, skipped = fix_discovery_obj(obj)
    else:
        new_obj, changes, skipped = fix_jwks_obj(obj)
    new_text = json.dumps(new_obj, ensure_ascii=False, indent=2) + "\n"
    return {"kind": kind, "text": new_text, "changes": changes, "skipped": skipped, "changed": new_text != text}


def write_fixed(text: str, out_path: str | Path, kind: str = "auto", overwrite: bool = False) -> dict:
    out = Path(out_path).expanduser()
    if out.exists() and not overwrite:
        raise FileExistsError(f"{out} 가 이미 있다 — 새 파일 경로를 주세요")
    if out.suffix.lower() not in ALLOWED_SUFFIXES:
        raise ValueError("출력은 .json 으로 주세요")
    outcome = fix_text(text, kind)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(outcome["text"], encoding="utf-8")
    outcome["path"] = str(out)
    return outcome


def harden_plan(bundle: M.Bundle, result: audit_mod.AuditResult) -> dict:
    hit = result.rules_hit
    auto: list[str] = []
    human: list[str] = []
    for rule_id in sorted(hit, key=lambda r: (RULES[r].area, r)):
        if rule_id in FIXABLE_DISCOVERY or rule_id in FIXABLE_JWKS:
            auto.append(rule_id)
        elif RULES[rule_id].severity in ("block", "warn", "hold"):
            human.append(rule_id)
    return {"auto": auto, "human": human}


def verification_plan(bundle: M.Bundle) -> list[str]:
    """실제 IdP·검증기로 확인할 순서. 이 도구는 그 명령을 실행하지 않는다."""
    steps: list[str] = []
    n = 1
    if bundle.discovery is not None and bundle.discovery.is_dict():
        issuer = bundle.discovery.issuer()
        page = bundle.discovery.source_url or bundle.expected.discovery_url or \
            (f"{issuer.rstrip('/')}/.well-known/openid-configuration" if issuer else "<discovery URL>")
        steps.append(f"{n}. discovery URL({page}) 을 그대로 받아 `issuer` 가 URL 기준 값과 문자 하나까지 같은지 본다")
        n += 1
        jwks_uri = bundle.discovery.jwks_uri()
        if jwks_uri:
            steps.append(f"{n}. `curl -s {jwks_uri} | jq '.keys[] | {{kid,kty,alg,use}}'` 로 키를 받아 토큰 `kid` 와 맞춘다")
            n += 1
    steps.append(f"{n}. 샘플 토큰을 발급자에서 하나 받아 서명을 확인한다 — `jwt.decode(token, jwt.PyJWKSet.from_dict(jwks), "
                 "algorithms=[허용 목록], audience=…, issuer=…, leeway=…)` 또는 `oidc-guard check <폴더>`")
    n += 1
    steps.append(f"{n}. 만료 경계: exp 를 기준 시각 ±leeway 로 바꿔 발급해 경계에서 같은 판정이 나오는지 본다")
    n += 1
    steps.append(f"{n}. audience·azp: 다른 서비스 audience 토큰이 거부되는지, aud 가 둘일 때 azp 가 맞는지 본다")
    n += 1
    steps.append(f"{n}. PKCE: 인가 코드 요청에 code_challenge_method=S256 을 넣어 실제 흐름을 한 번 끝까지 돌린다")
    n += 1
    steps.append(f"{n}. RFC 9207: 인가 응답에 `iss` 파라미터가 실려 오고 클라이언트가 그 값을 검증하는지 본다")
    n += 1
    steps.append(f"{n}. 시계: 서버 NTP 오차가 leeway({bundle.expected.leeway_s}s) 안인지 보고, 토큰·헤더 크기 제한(8KB)을 건다")
    steps.append("※ 이 도구는 IdP 에 로그인하거나 네트워크를 쓰지 않는다 — 위 명령도 대신 실행하지 않는다.")
    return steps
