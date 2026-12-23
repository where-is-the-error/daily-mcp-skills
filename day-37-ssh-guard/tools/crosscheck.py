#!/usr/bin/env python3
"""독립 구현 대조 — 우리 키 파서 vs cryptography · paramiko, 예제 개인키 vs cryptography.

    python3 tools/crosscheck.py            # work/crosscheck.json

· 공개키: GitHub 사용자들의 공개 SSH 키(https://github.com/<user>.keys)를 받아
  우리 파서의 형식·비트·지문(MD5)을 cryptography 와 paramiko 에서 읽은 값과 맞댄다.
· 개인키: examples/ 와 합성 개인키를 cryptography.load_ssh_private_key 로 열어
  형식·비트·암호 유무를 맞댄다.
파일은 저장하지 않는다 (개수·일치 수만 남긴다).
"""

from __future__ import annotations

import base64
import hashlib
import json
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import sshkit as K  # noqa: E402
from ssh_guard import keys as keys_mod  # noqa: E402

from cryptography.hazmat.primitives import serialization  # noqa: E402

try:
    import paramiko  # type: ignore
except Exception:  # pragma: no cover
    paramiko = None

USERS = [
    "torvalds", "gaearon", "sindresorhus", "yyx990803", "defunkt", "mojombo", "antirez", "tj",
    "paulirish", "jashkenas", "bmizerany", "dhh", "jordansissel", "mitchellh", "substack",
    "mitsuhiko", "kennethreitz", "nvie", "tjholowaychuk", "creationix", "isaacs", "feross",
    "wooorm", "rich-harris", "EvanYou", "developit", "andywer", "bvaughn", "acdlite",
    "sebmarkbage", "zpao", "kenwheeler", "jakearchibald", "addyosmani", "kentcdodds",
    "daneden", "jgthms", "addyosmani", "sindresorhus", "rstacruz",
    "bradfitz", "kelseyhightower", "davecheney", "rakyll", "mattn", "mislav", "orta",
    "robpike", "rsc", "jgm", "BurntSushi", "sharkdp", "sstephenson", "alexcrichton",
    "seanmonstar", "dtolnay", "nolanlawson", "carllerche", "kornelski",
]


def _crypto_bits(key) -> tuple[str, int | None]:
    name = type(key).__name__
    if "Ed25519" in name:
        return "ssh-ed25519", 256
    if "RSA" in name:
        return "ssh-rsa", key.key_size
    if "EC" in name and hasattr(key, "key_size"):
        size = key.key_size
        return f"ecdsa-sha2-nistp{size}", size
    if "DSAPublic" in name or "DSA" in name:
        return "ssh-dss", key.key_size
    return name, None


def fetch_github_keys() -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    seen_users = []
    for user in USERS:
        if user in seen_users:
            continue
        seen_users.append(user)
        try:
            response = httpx.get(f"https://github.com/{user}.keys", timeout=15.0,
                                 follow_redirects=True)
        except httpx.HTTPError:
            continue
        if response.status_code != 200:
            continue
        for line in response.text.splitlines():
            line = line.strip()
            if line:
                out.append((user, line))
    return out


def main() -> int:
    report: dict = {"public_keys": {}, "private_keys": {}}
    lines = fetch_github_keys()
    report["public_keys"]["users_tried"] = len(set(USERS))
    report["public_keys"]["keys"] = len(lines)

    start = time.perf_counter()
    parsed = [keys_mod.parse_public_key_line(line) for _, line in lines]
    elapsed = time.perf_counter() - start
    report["public_keys"]["parse_ms"] = round(elapsed * 1000, 1)
    ok = [p for p in parsed if p.key is not None]
    report["public_keys"]["parsed"] = len(ok)
    report["public_keys"]["parse_errors"] = len(lines) - len(ok)

    by_type: dict[str, int] = {}
    for item in ok:
        by_type[item.key.key_type] = by_type.get(item.key.key_type, 0) + 1
    report["public_keys"]["by_type"] = dict(sorted(by_type.items(), key=lambda kv: -kv[1]))

    fp_check = 0
    fp_total = 0
    for user, line in lines:
        parts = line.split()
        if len(parts) < 2:
            continue
        blob = base64.b64decode(parts[1])
        fp_total += 1
        our = keys_mod.parse_public_key_line(line)
        if our.key and our.key.fingerprint == "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("="):
            fp_check += 1
    report["public_keys"]["sha256_fingerprint_selfcheck"] = f"{fp_check}/{fp_total}"

    crypto_ok = crypto_total = crypto_excluded = 0
    paramiko_ok = paramiko_total = paramiko_excluded = 0
    mismatches: list[str] = []
    for user, line in lines:
        our = keys_mod.parse_public_key_line(line)
        if our.key is None:
            continue
        if our.key.key_type.startswith("sk-"):
            crypto_excluded += 1
            if paramiko is not None:
                paramiko_excluded += 1
            continue
        try:
            pub = serialization.load_ssh_public_key(line.encode())
            name, bits = _crypto_bits(pub)
            crypto_total += 1
            if name == our.key.key_type and bits == our.key.bits:
                crypto_ok += 1
            else:
                mismatches.append(f"{user}: cryptography {name}/{bits} vs ours {our.key.key_type}/{our.key.bits}")
        except Exception:
            crypto_excluded += 1
        if paramiko is not None:
            try:
                parts = line.split()
                blob = base64.b64decode(parts[1])
                pkey = paramiko.PKey.from_type_string(parts[0], blob)
                paramiko_total += 1
                md5 = "MD5:" + ":".join(f"{b:02x}" for b in pkey.get_fingerprint())
                our_md5 = "MD5:" + ":".join(f"{b:02x}" for b in hashlib.md5(our.key.blob).digest())
                if pkey.get_bits() == our.key.bits and our_md5 == md5:
                    paramiko_ok += 1
                else:
                    mismatches.append(f"{user}: paramiko {pkey.get_bits()}/{md5} vs ours {our.key.bits}/{our_md5}")
            except Exception:
                paramiko_excluded += 1
    report["public_keys"]["cryptography"] = {
        "compared": crypto_total, "match": crypto_ok, "excluded_unsupported": crypto_excluded,
    }
    report["public_keys"]["paramiko"] = {
        "compared": paramiko_total, "match": paramiko_ok, "excluded_unsupported": paramiko_excluded,
    }
    report["public_keys"]["mismatches"] = mismatches[:20]

    # ---- 개인키: 예제 + 합성
    priv_cases = []
    after_key = ROOT / "examples" / "after" / "id_ed25519_after"
    before_key = ROOT / "examples" / "before" / "id_ed25519_before"
    if after_key.exists():
        priv_cases.append(("examples/after/id_ed25519_after", after_key.read_text(), b"ssh-guard-example"))
    if before_key.exists():
        priv_cases.append(("examples/before/id_ed25519_before", before_key.read_text(), None))
    priv_cases.append(("kit/ED_PRIV_ENC", K.ED_PRIV_ENC, b"test-pass"))
    priv_cases.append(("kit/ED_PRIV", K.ED_PRIV, None))
    priv_cases.append(("kit/RSA2048_PRIV", K.RSA2048_PRIV, None))
    priv_ok = 0
    priv_total = 0
    priv_details = []
    for name, text, password in priv_cases:
        ours = keys_mod.parse_private_key_text(text)
        try:
            key = serialization.load_ssh_private_key(text.encode(), password=password)
            cname, bits = _crypto_bits(key.public_key())
            priv_total += 1
            good = (cname == ours.key_type and bits == ours.bits and (password is not None) == ours.encrypted)
            priv_ok += int(good)
            priv_details.append({"name": name, "ours": [ours.key_type, ours.bits, ours.encrypted],
                                 "cryptography": [cname, bits, password is not None], "match": good})
        except Exception as exc:
            priv_details.append({"name": name, "error": str(exc)})
    report["private_keys"] = {"compared": priv_total, "match": priv_ok, "details": priv_details}

    out = ROOT / "work" / "crosscheck.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
