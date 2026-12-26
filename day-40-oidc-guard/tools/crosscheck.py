#!/usr/bin/env python3
"""독립 구현과 대조 — PyJWT 2.x 와 같은 입력에서 같은 판정이 나오는가.

    python tools/crosscheck.py                          # 토큰 판정 행렬 (네트워크 없음)
    python tools/crosscheck.py --corpus /tmp/corpus     # + 공개 JWKS 를 PyJWK·cryptography 로 대조

① 토큰 판정: 서명 알고리즘 6종 × exp·nbf·iat·aud·iss·exp 타입 조합을 만들어
   oidc-guard 의 verify_token 판정(수락/거부)과 PyJWT jwt.decode 의 성공/예외를 맞대어 센다.
② 서명: 같은 키(child) 로 서명한 유효 토큰과 1바이트 변조 토큰을 양쪽이 같은지 본다.
③ JWKS: 공개 IdP 41곳의 JWKS 키를 oidc-guard 파서와 PyJWK + cryptography 로 읽어
   kty·kid·alg·비트 수·곡선이 같은지 센다 (PyJWT 가 JWS 용이 아니라 거부하는 enc 키는 따로 센다).
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import jwt  # noqa: E402
from cryptography.hazmat.primitives import hashes  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding as asym_padding, rsa  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature  # noqa: E402

from oidc_guard import audit as A  # noqa: E402
from oidc_guard import jwtcodec as J  # noqa: E402
from oidc_guard import jwks as JW  # noqa: E402
from oidc_guard import model as M  # noqa: E402
from oidc_guard import verify as V  # noqa: E402

ISSUER = "https://issuer.example.test"
AUDIENCES = ["api-a", "api-b"]
LEEWAY = 60
PYJWT_SUBSET = ("exp_present", "exp", "nbf", "iat", "iss", "aud")


def _b64int(n: int) -> str:
    return J.b64url_encode(n.to_bytes((n.bit_length() + 7) // 8, "big"))


def _rsa_jwk(priv, kid, alg):
    nums = priv.public_key().public_numbers()
    return {"kty": "RSA", "kid": kid, "alg": alg, "use": "sig", "n": _b64int(nums.n), "e": _b64int(nums.e)}


def _ec_jwk(pub, kid, alg):
    nums = pub.public_numbers()
    size = {"ES256": 32, "ES384": 48, "ES512": 66}[alg]
    crv = {"ES256": "P-256", "ES384": "P-384", "ES512": "P-521"}[alg]
    return {"kty": "EC", "kid": kid, "alg": alg, "use": "sig", "crv": crv,
            "x": J.b64url_encode(nums.x.to_bytes(size, "big")),
            "y": J.b64url_encode(nums.y.to_bytes(size, "big"))}


def _okp_jwk(pub, kid):
    return {"kty": "OKP", "kid": kid, "alg": "EdDSA", "use": "sig", "crv": "Ed25519",
            "x": J.b64url_encode(pub.public_bytes_raw())}


class Signer:
    def __init__(self, alg: str, key, secret: bytes | None = None):
        self.alg = alg
        self.key = key
        self.secret = secret

    def sign(self, data: bytes) -> bytes:
        if self.alg == "HS256":
            return hmac.new(self.secret, data, hashlib.sha256).digest()
        if self.alg == "RS256":
            return self.key.sign(data, asym_padding.PKCS1v15(), hashes.SHA256())
        if self.alg == "PS256":
            return self.key.sign(data, asym_padding.PSS(mgf=asym_padding.MGF1(hashes.SHA256()),
                                                       salt_length=32), hashes.SHA256())
        if self.alg in ("ES256", "ES384"):
            h = hashes.SHA256() if self.alg == "ES256" else hashes.SHA384()
            der = self.key.sign(data, ec.ECDSA(h))
            r, s = decode_dss_signature(der)
            half = 32 if self.alg == "ES256" else 48
            return r.to_bytes(half, "big") + s.to_bytes(half, "big")
        if self.alg == "EdDSA":
            return self.key.sign(data)
        raise ValueError(self.alg)


def build_keys():
    out = {}
    rsa_priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    out["RS256"] = (Signer("RS256", rsa_priv), _rsa_jwk(rsa_priv, "rsa-1", "RS256"))
    out["PS256"] = (Signer("PS256", rsa_priv), _rsa_jwk(rsa_priv, "rsa-1", "PS256"))
    ec256 = ec.generate_private_key(ec.SECP256R1())
    out["ES256"] = (Signer("ES256", ec256), _ec_jwk(ec256.public_key(), "ec-256", "ES256"))
    ec384 = ec.generate_private_key(ec.SECP384R1())
    out["ES384"] = (Signer("ES384", ec384), _ec_jwk(ec384.public_key(), "ec-384", "ES384"))
    ed = ed25519.Ed25519PrivateKey.generate()
    out["EdDSA"] = (Signer("EdDSA", ed), _okp_jwk(ed.public_key(), "ed-1"))
    secret = b"a-very-long-random-secret-0123456789abcdef"
    out["HS256"] = (Signer("HS256", None, secret), {"kty": "oct", "kid": "hmac-1", "alg": "HS256",
                                                    "use": "sig", "k": J.b64url_encode(secret)})
    return out


def _ours_verdict(bundle: M.Bundle, token: str) -> tuple[bool, list[str]]:
    entry = M.add_token_text(bundle, token, label="t", kind="token")
    bundle.tokens = [entry]
    res = V.verify_token(bundle, entry)
    subset = [c for c in res.checks if c.name in PYJWT_SUBSET]
    sig = res.signature
    sig_ok = bool(sig and sig.ok())
    accepted = sig_ok and all(c.ok for c in subset)
    failed = [c.name for c in subset if not c.ok] + ([] if sig_ok else ["signature"])
    return accepted, failed


def run_token_matrix(keys) -> dict:
    now = int(time.time())
    exp_states = {
        "exp-future": now + 3600,
        "exp-past": now - 3600,
        "exp-leeway-past": now - LEEWAY - 20,
        "exp-missing": "MISSING",
    }
    nbf_states = {"nbf-none": "MISSING", "nbf-past": now - 10, "nbf-future": now + 3600}
    iat_states = {"iat-none": "MISSING", "iat-past": now - 10, "iat-future": now + 3600, "iat-str": "not-a-number"}
    aud_states = {
        "aud-match": "api-a",
        "aud-other": "api-z",
        "aud-list-match": ["api-a", "x"],
        "aud-list-other": ["x", "y"],
        "aud-list-invalid": [1, 2],
        "aud-missing": "MISSING",
    }
    iss_states = {"iss-match": ISSUER, "iss-other": "https://other.example.test", "iss-missing": "MISSING",
                  "iss-int": 123}

    total = agree = 0
    mismatches: list[dict] = []
    header_total = header_agree = 0
    sig_total = sig_agree = 0

    def compare(alg: str, payload: dict, kr: dict, label: str, tamper: bool = False):
        nonlocal total, agree, header_total, header_agree, sig_total, sig_agree
        signer, jwk = keys[alg]
        token = J.encode_token({"alg": alg, "typ": "JWT", "kid": jwk["kid"]}, payload, signer.sign)
        if tamper:
            h, p, s = token.split(".")
            token = f"{h}.{p}.{s[:-2]}{'A' if s[-2] != 'A' else 'B'}{s[-1]}"
        bundle = M.Bundle(jwks=JW.parse_jwks({"keys": [jwk]}))
        bundle.expected = M.Expected(issuer=ISSUER, audiences=AUDIENCES, leeway_s=LEEWAY, now=now)
        if alg == "HS256":
            bundle.expected.hmac_secret = keys[alg][0].secret.decode()
        ours, failed = _ours_verdict(bundle, token)
        py_key = jwt.PyJWK(jwk).key
        try:
            jwt.decode(token, py_key, algorithms=[alg], audience=AUDIENCES, issuer=ISSUER,
                       leeway=LEEWAY, options={"require": ["exp"]})
            theirs, err = True, None
        except jwt.PyJWTError as exc:
            theirs, err = False, f"{type(exc).__name__}: {exc}"
        total += 1
        if ours == theirs:
            agree += 1
        else:
            mismatches.append({"label": label, "alg": alg, "ours": ours, "theirs": theirs,
                               "failed": failed, "pyjwt": err, "payload": {k: v for k, v in payload.items()}})
        if tamper:
            sig_total += 1
            sig_agree += int(ours == theirs)
        else:
            hdr = jwt.get_unverified_header(token)
            parsed = J.parse_token(token)
            header_total += 1
            if hdr.get("alg") == parsed.header.get("alg") and hdr.get("kid") == parsed.header.get("kid") \
                    and hdr.get("typ") == parsed.header.get("typ"):
                header_agree += 1

    for alg in ("RS256", "PS256", "ES256", "ES384", "EdDSA", "HS256"):
        for exp_name, exp_val in exp_states.items():
            for nbf_name, nbf_val in nbf_states.items():
                for iat_name, iat_val in iat_states.items():
                    for aud_name, aud_val in aud_states.items():
                        payload = {"iss": ISSUER, "sub": "user-1", "jti": "j-1"}
                        if exp_val != "MISSING":
                            payload["exp"] = exp_val
                        if nbf_val != "MISSING":
                            payload["nbf"] = nbf_val
                        if iat_val != "MISSING":
                            payload["iat"] = iat_val
                        if aud_val != "MISSING":
                            payload["aud"] = aud_val
                        compare(alg, payload, keys[alg][1],
                                f"{alg}/{exp_name}/{nbf_name}/{iat_name}/{aud_name}")
    # iss 변형과 exp 타입 변형
    for alg in ("RS256", "ES256", "HS256"):
        for iss_name, iss_val in iss_states.items():
            payload = {"sub": "user-1", "aud": "api-a", "exp": now + 3600, "iat": now}
            if iss_val != "MISSING":
                payload["iss"] = iss_val
            compare(alg, payload, keys[alg][1], f"{alg}/{iss_name}")
        for exp_name, exp_val in {"exp-str-num": str(now + 3600), "exp-bad-str": "soon", "exp-float": (now + 3600) + 0.5,
                                  "exp-null": None, "exp-bool": True, "exp-str-past": str(now - 3600)}.items():
            payload = {"iss": ISSUER, "sub": "user-1", "aud": "api-a", "exp": exp_val, "iat": now}
            compare(alg, payload, keys[alg][1], f"{alg}/{exp_name}")
    # 1바이트 변조 서명
    for alg in ("RS256", "PS256", "ES256", "ES384", "EdDSA", "HS256"):
        payload = {"iss": ISSUER, "sub": "user-1", "aud": "api-a", "exp": now + 3600, "iat": now, "nbf": now}
        compare(alg, payload, keys[alg][1], f"{alg}/tampered", tamper=True)

    return {"cases": total, "agree": agree, "disagree": total - agree, "mismatches": mismatches[:20],
            "header_cases": header_total, "header_agree": header_agree,
            "signature_tamper_cases": sig_total, "signature_tamper_agree": sig_agree,
            "pyjwt_version": jwt.__version__}


def _pine_curve(pub) -> str:
    name = type(pub.curve).__name__
    return {"SECP256R1": "P-256", "SECP384R1": "P-384", "SECP521R1": "P-521", "SECP256K1": "secp256k1"}.get(name, name)


def run_jwks_corpus(corpus: Path) -> dict:
    files = sorted(corpus.glob("jwks_*.json"))
    keys_total = pyjwt_accepted = 0
    field_mismatch = 0
    bit_mismatch = 0
    rejected_by_pyjwt: dict[str, int] = {}
    mismatches: list[dict] = []
    x5c_total = x5c_expired = 0
    for path in files:
        try:
            obj = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        ours = JW.parse_jwks(obj)
        if ours.error:
            continue
        for key in ours.keys:
            keys_total += 1
            if key.x5c_cert is not None:
                x5c_total += 1
                expired, _ = JW.check_x5c_times(key, JW.utc(int(time.time())))
                x5c_expired += int(expired)
            raw = key.raw if isinstance(key.raw, dict) else {}
            try:
                py = jwt.PyJWK(raw)
            except Exception as exc:  # noqa: BLE001
                reason = f"{type(exc).__name__}: {str(exc)[:60]}"
                rejected_by_pyjwt[reason] = rejected_by_pyjwt.get(reason, 0) + 1
                continue
            pyjwt_accepted += 1
            ok = (py.key_type == key.kty and (py.key_id or None) == (key.kid or None))
            if key.alg is not None:   # JWK 에 alg 가 없으면 PyJWK 는 kty 로 추정한 이름을 준다
                ok = ok and py.algorithm_name == key.alg
            py_key = py.key
            if isinstance(py_key, rsa.RSAPublicKey):
                ok = ok and key.bits == py_key.key_size
                if key.bits != py_key.key_size:
                    bit_mismatch += 1
            elif isinstance(py_key, ec.EllipticCurvePublicKey):
                ok = ok and key.crv == _pine_curve(py_key)
                if key.crv != _pine_curve(py_key):
                    bit_mismatch += 1
            if not ok:
                field_mismatch += 1
                mismatches.append({"file": path.name, "index": key.index, "ours": key.summary(),
                                   "pyjwt": f"{py.key_type}/{py.algorithm_name}/{py.key_id}"})
    return {"jwks_files": len(files), "keys_total": keys_total, "pyjwt_accepted": pyjwt_accepted,
            "pyjwt_rejected": sum(rejected_by_pyjwt.values()), "pyjwt_rejected_reasons": rejected_by_pyjwt,
            "field_mismatch": field_mismatch, "bit_or_curve_mismatch": bit_mismatch,
            "x5c_certs": x5c_total, "x5c_expired": x5c_expired, "mismatches": mismatches[:20]}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", help="JWKS 원문 폴더 (corpus_probe.py --save 로 받은 곳)")
    parser.add_argument("--out", default=str(ROOT / "work" / "crosscheck.json"))
    args = parser.parse_args()

    keys = build_keys()
    tokens = run_token_matrix(keys)
    report = {"token_matrix": tokens}
    print(f"PyJWT {tokens['pyjwt_version']} · 토큰 판정 {tokens['cases']}건 중 일치 {tokens['agree']} "
          f"(불일치 {tokens['disagree']}) · 헤더 {tokens['header_agree']}/{tokens['header_cases']} · "
          f"서명 1바이트 변조 {tokens['signature_tamper_agree']}/{tokens['signature_tamper_cases']}")
    for mm in tokens["mismatches"][:5]:
        print("  불일치:", mm["label"], "ours", mm["ours"], "theirs", mm["theirs"], mm["failed"], mm["pyjwt"])
    if args.corpus:
        corpus = run_jwks_corpus(Path(args.corpus))
        report["jwks_corpus"] = corpus
        print(f"JWKS {corpus['jwks_files']}개 · 키 {corpus['keys_total']} · PyJWK 수락 {corpus['pyjwt_accepted']} "
              f"(거부 {corpus['pyjwt_rejected']}) · 필드 불일치 {corpus['field_mismatch']} · "
              f"비트/곡선 불일치 {corpus['bit_or_curve_mismatch']} · x5c {corpus['x5c_certs']} (만료 {corpus['x5c_expired']})")
        for reason, count in corpus["pyjwt_rejected_reasons"].items():
            print(f"  PyJWK 거부 {count}: {reason}")
        for mm in corpus["mismatches"][:5]:
            print("  불일치:", mm)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
