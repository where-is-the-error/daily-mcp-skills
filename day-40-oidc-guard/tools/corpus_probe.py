#!/usr/bin/env python3
"""공개 OIDC IdP 의 discovery 문서와 JWKS 를 받아 oidc-guard 로 실측한다.

    python tools/corpus_probe.py                       # 41개 IdP 를 받아 work/corpus-report.json
    python tools/corpus_probe.py --save /tmp/corpus    # 원문을 폴더에 저장 (저장소에는 안 넣음)
    python tools/corpus_probe.py --offline /tmp/corpus # 저장해 둔 원문으로 다시 계산

아무것도 수정하지 않고 GET 만 한다. 원문은 저장소에 넣지 않는다.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import sys
import time
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from oidc_guard import audit as A  # noqa: E402
from oidc_guard import model as M  # noqa: E402
from oidc_guard.rules import RULES  # noqa: E402

UA = {"User-Agent": "oidc-guard-probe/0.1 (read-only audit)", "Accept": "application/json"}

ISSUERS = [
    "https://accounts.google.com",
    "https://login.microsoftonline.com/common/v2.0",
    "https://login.microsoftonline.com/organizations/v2.0",
    "https://login.microsoftonline.com/consumers/v2.0",
    "https://login.microsoftonline.com/9188040d-6c67-4c5b-b112-36a304b66dad/v2.0",
    "https://sts.windows.net/9188040d-6c67-4c5b-b112-36a304b66dad",
    "https://sts.windows.net/common",
    "https://appleid.apple.com",
    "https://gitlab.com",
    "https://auth.atlassian.com",
    "https://login.yahoo.com",
    "https://api.login.yahoo.com",
    "https://kauth.kakao.com",
    "https://access.line.me",
    "https://slack.com",
    "https://accounts.spotify.com",
    "https://id.twitch.tv/oauth2",
    "https://www.paypal.com",
    "https://www.linkedin.com/oauth",
    "https://discord.com",
    "https://huggingface.co",
    "https://login.salesforce.com",
    "https://door.casdoor.com",
    "https://www.dropbox.com",
    "https://nid.naver.com",
    "https://oauth.telegram.org",
    "https://www.facebook.com",
    "https://login.live.com",
    "https://ims-na1.adobelogin.com",
    "https://login.eveonline.com",
    "https://accounts.firefox.com",
    "https://auth.riotgames.com",
    "https://login.docker.com",
    "https://token.actions.githubusercontent.com",
    "https://sso.redhat.com/auth/realms/redhat-external",
    "https://accounts.shopify.com",
    "https://auth0.auth0.com",
    "https://samples.auth0.com",
    "https://mcp.linear.app",
    "https://auth.openai.com",
    "https://mcp.heroku.com",
]


def slug(url: str) -> str:
    return url.replace("https://", "").replace("/", "_")


def get(url: str, timeout: float = 15.0):
    started = time.perf_counter()
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read(2_000_000)
        return resp.status, body, int((time.perf_counter() - started) * 1000)


def probe_one(issuer: str, save_dir: Path | None = None, offline: Path | None = None) -> dict:
    record: dict = {"issuer_hint": issuer}
    url = issuer.rstrip("/") + "/.well-known/openid-configuration"
    record["discovery_url"] = url
    if offline is not None:
        dpath = offline / f"disc_{slug(issuer)}.json"
        if not dpath.exists():
            record["error"] = "offline 파일 없음"
            return record
        body = dpath.read_bytes()
        status, ms = 200, 0
    else:
        try:
            status, body, ms = get(url)
        except Exception as exc:  # noqa: BLE001
            record["error"] = f"{type(exc).__name__}: {exc}"[:160]
            return record
    record["status"] = status
    record["ms"] = ms
    record["bytes"] = len(body)
    try:
        disc = json.loads(body)
    except ValueError:
        record["error"] = "JSON 아님"
        return record
    if not isinstance(disc, dict) or "issuer" not in disc:
        record["error"] = "issuer 없음"
        return record
    record["issuer"] = disc.get("issuer")
    record["doc_sha"] = hashlib.sha256(body).hexdigest()[:12]
    if save_dir is not None:
        save_dir.mkdir(parents=True, exist_ok=True)
        (save_dir / f"disc_{slug(issuer)}.json").write_bytes(body)

    bundle = M.Bundle()
    M.add_discovery_text(bundle, body.decode("utf-8", "replace"), source_url=url)
    jwks_uri = disc.get("jwks_uri")
    record["has_jwks"] = False
    if isinstance(jwks_uri, str) and jwks_uri:
        jpath = (offline / f"jwks_{slug(issuer)}.json") if offline is not None else None
        jbody = None
        if jpath is not None and jpath.exists():
            jbody = jpath.read_bytes()
        elif offline is None:
            try:
                _, jbody, _ = get(jwks_uri)
            except Exception as exc:  # noqa: BLE001
                record["jwks_error"] = f"{type(exc).__name__}: {exc}"[:120]
        if jbody is not None:
            try:
                json.loads(jbody)
                M.add_jwks_text(bundle, jbody.decode("utf-8", "replace"), source_url=jwks_uri)
                record["has_jwks"] = True
                if save_dir is not None:
                    save_dir.mkdir(parents=True, exist_ok=True)
                    (save_dir / f"jwks_{slug(issuer)}.json").write_bytes(jbody)
            except ValueError:
                record["jwks_error"] = "JWKS JSON 아님"
    result = A.audit_bundle(bundle)
    record["score"] = result.score
    record["verdict"] = result.verdict
    record["counts"] = dict(result.counts)
    record["rules"] = sorted(result.rules_hit)
    if bundle.jwks is not None:
        keys = bundle.jwks.keys
        record["keys"] = len(keys)
        record["kinds"] = dict(Counter(k.kty or "?" for k in keys))
        rsa_bits = [k.bits for k in keys if k.kty == "RSA" and k.bits]
        record["rsa_bits_min"] = min(rsa_bits) if rsa_bits else None
        record["rsa_bits_max"] = max(rsa_bits) if rsa_bits else None
        record["ec_curves"] = sorted({k.crv for k in keys if k.kty == "EC" and k.crv})
        record["x5c_certs"] = sum(1 for k in keys if k.x5c_cert is not None)
        record["private_keys"] = sum(1 for k in keys if k.private_members)
        record["oct_keys"] = sum(1 for k in keys if k.kty == "oct")
    record["discovery_audit"] = sorted(r for r in record["rules"] if RULES[r].area == "discovery")
    return record


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--save", help="원문 discovery·JWKS 를 저장할 폴더")
    parser.add_argument("--offline", help="저장해 둔 폴더에서 읽는다")
    parser.add_argument("--out", default=str(ROOT / "work" / "corpus-report.json"))
    parser.add_argument("--workers", type=int, default=10)
    args = parser.parse_args()

    save_dir = Path(args.save) if args.save else None
    offline = Path(args.offline) if args.offline else None
    if offline is not None:
        records = [probe_one(i, offline=offline) for i in ISSUERS]
    else:
        with concurrent.futures.ThreadPoolExecutor(args.workers) as pool:
            records = list(pool.map(lambda i: probe_one(i, save_dir), ISSUERS))

    ok = [r for r in records if "issuer" in r]
    unique = {}
    for r in ok:
        unique.setdefault(r["doc_sha"], r)
    keys_total = sum(r.get("keys", 0) for r in ok)
    kinds = Counter()
    for r in ok:
        kinds.update(r.get("kinds") or {})
    rule_counts = Counter()
    for r in ok:
        rule_counts.update(r.get("rules", []))
    verdicts = Counter(r["verdict"] for r in ok)
    rsa_min_bits = [r["rsa_bits_min"] for r in ok if r.get("rsa_bits_min")]
    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "issuers_tried": len(ISSUERS),
        "docs_ok": len(ok),
        "unique_docs": len(unique),
        "jwks_docs": sum(1 for r in ok if r.get("has_jwks")),
        "keys_total": keys_total,
        "kinds": dict(kinds),
        "verdicts": dict(verdicts),
        "rsa_min_bits": min(rsa_min_bits) if rsa_min_bits else None,
        "rule_counts": dict(rule_counts.most_common()),
        "records": records,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"시도 {len(ISSUERS)} · 문서 {len(ok)} (고유 {len(unique)}) · JWKS {report['jwks_docs']} · 키 {keys_total} "
          f"({dict(kinds)}) · 판정 {dict(verdicts)}")
    print(f"RSA 최소 {report['rsa_min_bits']}bit · 규칙 걸린 수 상위: " +
          ", ".join(f"{k} {v}" for k, v in rule_counts.most_common(14)))
    failed = [r for r in records if "issuer" not in r]
    if failed:
        print(f"실패 {len(failed)}: " + ", ".join(r["issuer_hint"] for r in failed))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
