#!/usr/bin/env python3
"""공개 TLS 체인 실측 — 실제 인터넷 호스트에서 받은 인증서 체인을 cert-guard 로 잰다.

    python3 tools/corpus_probe.py            # work/corpus-report.json

인증서 파일은 저장소에 넣지 않는다(메모리에서만 다룬다). certifi 루트 저장소를 신뢰 기준으로 쓴다.
연결이 거부되는 호스트(badssl 일부)는 실패로 기록하고 넘어간다.
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import socket
import ssl
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cert_guard import audit as audit_mod  # noqa: E402
from cert_guard.chain import load_trust_store  # noqa: E402

HOSTS = [
    # 국내
    "naver.com", "www.naver.com", "daum.net", "kakao.com", "google.co.kr", "coupang.com",
    "gmarket.co.kr", "11st.co.kr", "nate.com", "tistory.com", "dcinside.com", "namu.wiki",
    "yna.co.kr", "chosun.com", "hani.co.kr", "korea.kr", "seoul.go.kr", "shinhan.com",
    "toss.im", "baemin.com", "musinsa.com", "oliveyoung.co.kr",
    # 해외
    "github.com", "api.github.com", "gitlab.com", "stackoverflow.com", "openai.com",
    "anthropic.com", "claude.ai", "google.com", "youtube.com", "instagram.com", "facebook.com",
    "x.com", "linkedin.com", "apple.com", "microsoft.com", "amazon.com", "aws.amazon.com",
    "cloudflare.com", "reddit.com", "wikipedia.org", "netflix.com", "paypal.com", "stripe.com",
    "nytimes.com", "bbc.co.uk", "dropbox.com", "slack.com", "zoom.us", "notion.so", "figma.com",
    "spotify.com", "twitch.tv", "discord.com", "pypi.org", "registry.npmjs.org", "docker.com",
    "ubuntu.com", "mozilla.org", "letsencrypt.org",
    # 일부러 어긋난 인증서(badssl) — 연결되는 것만
    "expired.badssl.com", "wrong.host.badssl.com", "self-signed.badssl.com",
    "sha1-intermediate.badssl.com", "1000-sans.badssl.com", "rsa1024.badssl.com",
    "ecc256.badssl.com", "sha256.badssl.com",
]


def fetch_chain(host: str, port: int = 443, timeout: float = 8.0, attempts: int = 2) -> list[str]:
    """검증하지 않는 핸드셰이크로 서버가 보내는 체인을 PEM 문자열 목록으로 받는다."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    last: Exception | None = None
    for _ in range(attempts):
        try:
            with socket.create_connection((host, port), timeout=timeout) as sock:
                with context.wrap_socket(sock, server_hostname=host) as tls:
                    chain = tls._sslobj.get_unverified_chain()
                    return [c.public_bytes() for c in chain]
        except (OSError, ssl.SSLError) as exc:  # 연결 거부·타임아웃
            last = exc
            time.sleep(0.3)
    raise last if last is not None else RuntimeError("no chain")


def probe_one(host: str, roots, roots_label: str, at: str) -> dict:
    started = time.perf_counter()
    try:
        pems = fetch_chain(host)
    except Exception as exc:
        return {"host": host, "ok": False, "error": f"{type(exc).__name__}: {exc}"[:120]}
    elapsed = (time.perf_counter() - started) * 1000
    text = "".join(p if p.endswith("\n") else p + "\n" for p in pems)
    audit = audit_mod.audit_text(text, name=f"{host}.pem", hostname=host, at_time=at, roots=roots,
                                 roots_label=roots_label)
    codes = sorted({f.id for f in audit.findings})
    leaf = audit.certs[0] if audit.certs else None
    return {
        "host": host, "ok": True, "ms": round(elapsed, 1), "certs": len(audit.certs),
        "bytes": len(text), "score": audit.score, "verdict": audit.verdict,
        "counts": audit.counts(), "codes": codes,
        "trusted": bool(audit.chain and audit.chain.trusted),
        "match": None if audit.match is None else audit.match.kind,
        "leaf_key": None if leaf is None else leaf.spki.key_type,
        "leaf_curve": None if leaf is None else leaf.spki.curve_name,
        "leaf_sig": None if leaf is None else leaf.sig_alg.name,
        "days_left": None if leaf is None else round((leaf.not_after - audit.at_time).total_seconds() / 86400, 1),
        "path_len": len(audit.chain.path) if audit.chain else 0,
    }


def main() -> int:
    roots, roots_label = load_trust_store("certifi")
    at_moment = datetime.now(timezone.utc).replace(microsecond=0)
    at = at_moment.strftime("%Y-%m-%dT%H:%M:%SZ")
    started = time.perf_counter()
    rows: list[dict] = []
    with cf.ThreadPoolExecutor(max_workers=12) as pool:
        futures = [pool.submit(probe_one, host, roots, roots_label, at) for host in HOSTS]
        for fut in cf.as_completed(futures):
            rows.append(fut.result())
    total_s = time.perf_counter() - started
    rows.sort(key=lambda r: HOSTS.index(r["host"]))
    ok = [r for r in rows if r["ok"]]
    failed = [r for r in rows if not r["ok"]]

    rule_counts: dict[str, int] = {}
    for r in ok:
        for code in r["codes"]:
            rule_counts[code] = rule_counts.get(code, 0) + 1
    verdicts = {"pass": 0, "warn": 0, "hold": 0}
    key_types: dict[str, int] = {}
    sig_algs: dict[str, int] = {}
    path_lens: dict[int, int] = {}
    for r in ok:
        verdicts[r["verdict"]] += 1
        key_types[r["leaf_key"]] = key_types.get(r["leaf_key"], 0) + 1
        sig_algs[r["leaf_sig"]] = sig_algs.get(r["leaf_sig"], 0) + 1
        path_lens[r["path_len"]] = path_lens.get(r["path_len"], 0) + 1

    report = {
        "generated_at": at,
        "roots": {"label": roots_label, "count": len(roots)},
        "hosts_attempted": len(HOSTS), "hosts_ok": len(ok), "hosts_failed": len(failed),
        "failed": [{"host": r["host"], "error": r["error"]} for r in failed],
        "certs_total": sum(r["certs"] for r in ok),
        "pem_bytes_total": sum(r["bytes"] for r in ok),
        "seconds": round(total_s, 2),
        "ms_median": round(statistics.median(r["ms"] for r in ok), 1),
        "score": {"median": round(statistics.median(r["score"] for r in ok), 1),
                  "min": min(r["score"] for r in ok), "max": max(r["score"] for r in ok)},
        "verdicts": verdicts,
        "trusted": sum(1 for r in ok if r["trusted"]),
        "match_kinds": {k: sum(1 for r in ok if r["match"] == k) for k in {r["match"] for r in ok}},
        "leaf_key_types": key_types,
        "leaf_sig_algs": sig_algs,
        "path_lens": {str(k): v for k, v in sorted(path_lens.items())},
        "days_left": {"median": round(statistics.median(r["days_left"] for r in ok), 1),
                      "min": min(r["days_left"] for r in ok), "max": max(r["days_left"] for r in ok)},
        "rule_counts": dict(sorted(rule_counts.items(), key=lambda kv: (-kv[1], kv[0]))),
        "hosts": rows,
    }
    out = ROOT / "work" / "corpus-report.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = {k: report[k] for k in ("hosts_attempted", "hosts_ok", "hosts_failed", "certs_total",
                                      "pem_bytes_total", "seconds", "ms_median", "score", "verdicts",
                                      "trusted", "match_kinds", "leaf_key_types", "path_lens",
                                      "days_left")}
    summary["top_rules"] = list(report["rule_counts"].items())[:12]
    summary["failed"] = report["failed"]
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"\n{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
