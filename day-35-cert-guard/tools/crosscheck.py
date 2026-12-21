#!/usr/bin/env python3
"""독립 구현 대조 — cert-guard 의 파서·서명 검증·호스트 맞춤·신뢰 판정을 다른 구현과 맞댄다.

    python3 tools/crosscheck.py            # work/crosscheck.json

기준 구현(대조용, 런타임 의존성 아님):
- `cryptography` 50 — 인증서 필드 파싱, 공개키 서명 검증, x509.verification(웹PKI 검증기)
- `openssl verify` — 체인·호스트 이름 검증 (외부 CLI)
코퍼스: certifi 루트 118개 + 실제 호스트에서 받은 TLS 체인(연결되는 것만). 파일은 저장소에 넣지 않는다.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import warnings
from datetime import datetime, timezone
from pathlib import Path

warnings.filterwarnings("ignore")

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, ed448, padding, rsa
from cryptography.x509.oid import ExtensionOID, NameOID
from cryptography.x509.verification import DNSName, PolicyBuilder, Store

ROOT = Path(__file__).resolve().parents[1]
TOOLS = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from cert_guard import audit as audit_mod  # noqa: E402
from cert_guard.chain import load_trust_store  # noqa: E402
from cert_guard.crypto import match_hostname, verify_signature  # noqa: E402
from cert_guard.pem import encode_pem, parse_pem  # noqa: E402
from cert_guard.x509 import Cert, parse_certificate  # noqa: E402
from corpus_probe import fetch_chain  # noqa: E402

CURVE_MAP = {"secp256r1": "prime256v1", "secp384r1": "secp384r1", "secp521r1": "secp521r1",
             "secp256k1": "secp256k1", "secp224r1": "secp224r1", "secp192r1": "secp192r1"}
KU_MAP = {
    "digital_signature": "digitalSignature", "content_commitment": "nonRepudiation",
    "key_encipherment": "keyEncipherment", "data_encipherment": "dataEncipherment",
    "key_agreement": "keyAgreement", "key_cert_sign": "keyCertSign", "crl_sign": "cRLSign",
    "encipher_only": "encipherOnly", "decipher_only": "decipherOnly",
}


def ref_fields(ref: x509.Certificate) -> dict:
    def first(name, oid):
        attrs = name.get_attributes_for_oid(oid)
        return attrs[0].value if attrs else None

    out: dict = {
        "subject_cn": first(ref.subject, NameOID.COMMON_NAME),
        "issuer_cn": first(ref.issuer, NameOID.COMMON_NAME),
        "serial": ref.serial_number,
        "version": ref.version.value + 1,
        "not_before": ref.not_valid_before_utc.isoformat(),
        "not_after": ref.not_valid_after_utc.isoformat(),
        "sig_oid": ref.signature_algorithm_oid.dotted_string,
    }
    pub = ref.public_key()
    if isinstance(pub, (rsa.RSAPublicKey,)):
        out.update(key_type="RSA", key_bits=pub.key_size, curve=None)
    elif isinstance(pub, ec.EllipticCurvePublicKey):
        out.update(key_type="EC", key_bits=pub.key_size, curve=CURVE_MAP.get(pub.curve.name, pub.curve.name))
    elif isinstance(pub, ed25519.Ed25519PublicKey):
        out.update(key_type="Ed25519", key_bits=256, curve=None)
    elif isinstance(pub, ed448.Ed448PublicKey):
        out.update(key_type="Ed448", key_bits=456, curve=None)
    else:
        out.update(key_type=type(pub).__name__, key_bits=None, curve=None)

    def ext(cls):
        try:
            return ref.extensions.get_extension_for_class(cls).value
        except x509.ExtensionNotFound:
            return None

    san = ext(x509.SubjectAlternativeName)
    out["san_dns"] = sorted(san.get_values_for_type(x509.DNSName)) if san else []
    ski = ext(x509.SubjectKeyIdentifier)
    out["ski"] = ski.digest.hex() if ski else None
    aki = ext(x509.AuthorityKeyIdentifier)
    out["aki"] = aki.key_identifier.hex() if aki and aki.key_identifier else None
    eku = ext(x509.ExtendedKeyUsage)
    out["eku"] = sorted(o.dotted_string for o in eku) if eku else None
    ku = ext(x509.KeyUsage)
    if ku is None:
        out["ku"] = None
    else:
        values = []
        for k, v in KU_MAP.items():
            try:
                if getattr(ku, k):
                    values.append(v)
            except ValueError:  # encipher_only/decipher_only 는 key_agreement 일 때만 정의된다
                pass
        out["ku"] = sorted(values)
    bc = ext(x509.BasicConstraints)
    out["bc"] = None if bc is None else (bc.ca, bc.path_length)
    return out


def our_fields(cert: Cert) -> dict:
    return {
        "subject_cn": cert.subj_cn,
        "issuer_cn": cert.issuer.cn,
        "serial": cert.serial,
        "version": cert.version,
        "not_before": cert.not_before.isoformat(),
        "not_after": cert.not_after.isoformat(),
        "sig_oid": cert.sig_alg.oid,
        "key_type": cert.spki.key_type,
        "key_bits": cert.spki.bits,
        "curve": cert.spki.curve_name,
        "san_dns": sorted(cert.dns_names),
        "ski": cert.ski,
        "aki": (cert.aki or {}).get("key_id"),
        "eku": sorted(cert.eku) if cert.eku is not None else None,
        "ku": sorted(cert.key_usage) if c_ku(cert) is not None else None,
        "bc": None if cert.basic_constraints is None else (cert.basic_constraints.ca,
                                                          cert.basic_constraints.path_len),
    }


def c_ku(cert: Cert):
    return cert.key_usage


def compare_fields(pems: list[str], counters: dict) -> list[str]:
    mismatches: list[str] = []
    for pem in pems:
        der = parse_pem(pem).cert_blocks()[0].der
        cert = parse_certificate(der)
        ref = x509.load_der_x509_certificate(der)
        ours, theirs = our_fields(cert), ref_fields(ref)
        for key, value in theirs.items():
            counters[key] = counters.get(key, 0) + 1
            if ours.get(key) != value:
                mismatches.append(f"{key}: ours={ours.get(key)!r} ref={value!r}")
        counters["cert"] = counters.get("cert", 0) + 1
    return mismatches


def ref_verify(child_der: bytes, issuer_der: bytes) -> bool | None:
    child = x509.load_der_x509_certificate(child_der)
    issuer = x509.load_der_x509_certificate(issuer_der)
    pub = issuer.public_key()
    try:
        params = child.signature_algorithm_parameters
        if isinstance(pub, rsa.RSAPublicKey):
            pub.verify(child.signature, child.tbs_certificate_bytes,
                       params if params is not None else padding.PKCS1v15(),
                       child.signature_hash_algorithm)
        elif isinstance(pub, ec.EllipticCurvePublicKey):
            pub.verify(child.signature, child.tbs_certificate_bytes, params)
        else:
            return None
        return True
    except InvalidSignature:
        return False
    except (UnsupportedAlgorithm, TypeError, ValueError):
        return None


def openssl_verify(leaf_pem: str, intermediates: list[str], ca_file: Path, host: str) -> int | None:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        leaf_path = folder / "leaf.pem"
        leaf_path.write_text(leaf_pem)
        untrusted = folder / "untrusted.pem"
        untrusted.write_text("".join(intermediates))
        args = ["openssl", "verify", "-CAfile", str(ca_file), "-verify_hostname", host]
        if intermediates:
            args += ["-untrusted", str(untrusted)]
        args.append(str(leaf_path))
        if not ca_file.exists():
            args = ["openssl", "verify", "-verify_hostname", host]
        result = subprocess.run(args, capture_output=True, text=True, check=False, timeout=20)
        return result.returncode


def main() -> int:
    import certifi
    roots, roots_label = load_trust_store("certifi")
    certifi_path = Path(certifi.where())
    root_pems = [encode_pem(r.der) for r in roots]

    # 1) certifi 루트 118개 필드 대조
    counters: dict[str, int] = {}
    mismatches: list[str] = []
    for pem in root_pems:
        mismatches += compare_fields([pem], counters)
    roots_compared = counters.get("cert", 0)

    # 2) 루트 자체 서명 검증 대조
    self_our_true = self_ref_true = self_disagree = self_unsupported = 0
    for pem in root_pems:
        der = parse_pem(pem).cert_blocks()[0].der
        cert = parse_certificate(der)
        ours, _ = verify_signature(cert, cert)
        theirs = ref_verify(der, der)
        if ours is None or theirs is None:
            self_unsupported += 1
            continue
        self_our_true += int(ours)
        self_ref_true += int(theirs)
        if ours != theirs:
            self_disagree += 1

    # 3) 실시간 체인 대조 (파싱 + 서명 + 호스트 이름 + 신뢰 판정 vs cryptography/openssl)
    from corpus_probe import HOSTS
    live: dict = {"attempted": len(HOSTS), "ok": 0, "certs": 0, "field_checks": 0,
                  "field_mismatches": 0, "sig_checked": 0, "sig_agree": 0, "sig_disagree": 0,
                  "sig_unsupported": 0, "trust_checks": 0, "trust_agree": 0,
                  "trust_disagree": [], "openssl_checks": 0, "openssl_agree": 0,
                  "openssl_disagree": [], "hostname_checks": 0, "hostname_agree": 0,
                  "hostname_disagree": [], "failed": []}
    at_moment = datetime.now(timezone.utc).replace(microsecond=0)
    at = at_moment.strftime("%Y-%m-%dT%H:%M:%SZ")
    store = Store(x509.load_pem_x509_certificates(certifi_path.read_bytes()))
    live_mismatch_samples: list[str] = []

    for host in HOSTS:
        try:
            pems = fetch_chain(host)
        except Exception as exc:
            live["failed"].append(host)
            continue
        live["ok"] += 1
        text = "".join(p if p.endswith("\n") else p + "\n" for p in pems)
        audit = audit_mod.audit_text(text, name=f"{host}.pem", hostname=host, at_time=at, roots=roots,
                                     roots_label=roots_label)
        live["certs"] += len(audit.certs)
        local_counters: dict[str, int] = {}
        live_mismatch_samples += compare_fields(pems, local_counters)
        live["field_checks"] += sum(local_counters.values())

        # 서명 대조: 체인 링크(자식, 발급자) 마다
        chain = audit.chain
        cert_ders = [c.der for c in audit.certs]
        for link in chain.links:
            if link.issuer is not None:
                issuer_der = cert_ders[link.issuer]
            elif chain.anchor_root_index is not None:
                issuer_der = roots[chain.anchor_root_index].der
            else:
                continue
            ours, _ = verify_signature(audit.certs[link.child],
                                       parse_certificate(issuer_der))
            theirs = ref_verify(cert_ders[link.child], issuer_der)
            live["sig_checked"] += 1
            if ours is None or theirs is None:
                live["sig_unsupported"] += 1
            elif ours == theirs:
                live["sig_agree"] += 1
            else:
                live["sig_disagree"] += 1

        # 신뢰·호스트 판정 대조: cryptography x509.verification (웹PKI)
        ours_ok = bool(chain.trusted and audit.match is not None and audit.match.matched)
        refs = [x509.load_pem_x509_certificate(p.encode()) for p in pems]
        try:
            verifier = PolicyBuilder().store(store).time(at_moment).build_server_verifier(DNSName(host))
            verifier.verify(refs[0], refs[1:])
            theirs_ok = True
        except Exception:
            theirs_ok = False
        live["trust_checks"] += 1
        if ours_ok == theirs_ok:
            live["trust_agree"] += 1
        else:
            live["trust_disagree"].append({"host": host, "ours": ours_ok, "cryptography": theirs_ok,
                                           "codes": sorted({f.id for f in audit.findings})})
        # 호스트 이름만 비교: 일부러 틀린 이름에 둘 다 거부하는가
        wrong = "wrong-" + host
        ours_wrong = match_hostname(audit.certs[chain.leaf], wrong).matched if chain.leaf is not None else False
        try:
            PolicyBuilder().store(store).time(at_moment).build_server_verifier(DNSName(wrong)).verify(
                refs[0], refs[1:])
            theirs_wrong = True
        except Exception:
            theirs_wrong = False
        live["hostname_checks"] += 1
        if (not ours_wrong) == (not theirs_wrong) or not theirs_ok:
            live["hostname_agree"] += 1
        elif ours_wrong == theirs_wrong:
            live["hostname_agree"] += 1
        else:
            live["hostname_disagree"].append({"host": host, "ours": ours_wrong,
                                              "cryptography": theirs_wrong})

        # openssl verify 대조
        code = openssl_verify(pems[0], pems[1:], certifi_path, host)
        if code is not None:
            live["openssl_checks"] += 1
            theirs_ssl = code == 0
            if theirs_ssl == ours_ok:
                live["openssl_agree"] += 1
            else:
                live["openssl_disagree"].append({"host": host, "ours": ours_ok, "openssl_exit": code})

    live["field_mismatches"] = len(live_mismatch_samples)
    report = {
        "generated_at": at,
        "roots": {"label": roots_label, "count": len(roots), "compared": roots_compared,
                  "field_checks": sum(v for k, v in counters.items() if k != "cert"),
                  "mismatches": len(mismatches), "mismatch_samples": mismatches[:10],
                  "self_sig_ours_true": self_our_true, "self_sig_ref_true": self_ref_true,
                  "self_sig_disagree": self_disagree, "self_sig_unsupported": self_unsupported},
        "live": live,
        "live_field_mismatch_samples": live_mismatch_samples[:10],
    }
    out = ROOT / "work" / "crosscheck.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\n{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
