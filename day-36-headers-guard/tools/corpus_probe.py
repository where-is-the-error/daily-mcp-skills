#!/usr/bin/env python3
"""공개 사이트 실측 — 실제로 받은 응답 헤더를 headers-guard 로 잰다.

    python3 tools/corpus_probe.py            # work/corpus-report.json

헤더 원문(CSP·Set-Cookie 포함)은 work/ 에만 남고 저장소에는 넣지 않는다. 각 사이트에서
GET 한 번(리다이렉트 따라감)만 보내고, 최종 응답의 헤더를 잰다. 호스트 이름만 맥락으로 준다.
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from headers_guard import audit as audit_mod  # noqa: E402
from headers_guard import rules as rules_mod  # noqa: E402

HOSTS = [
    # 국내
    "https://www.naver.com", "https://www.daum.net", "https://www.kakao.com", "https://www.google.co.kr",
    "https://www.coupang.com", "https://www.gmarket.co.kr", "https://www.11st.co.kr", "https://www.nate.com",
    "https://www.tistory.com", "https://www.dcinside.com", "https://namu.wiki", "https://www.yna.co.kr",
    "https://www.chosun.com", "https://www.hani.co.kr", "https://www.korea.kr", "https://www.seoul.go.kr",
    "https://www.shinhan.com", "https://toss.im", "https://www.baemin.com", "https://www.musinsa.com",
    "https://www.oliveyoung.co.kr", "https://www.kbcard.com", "https://www.ebay.co.kr", "https://www.sktelecom.com",
    # 해외
    "https://github.com", "https://gitlab.com", "https://stackoverflow.com", "https://openai.com",
    "https://www.anthropic.com", "https://claude.ai", "https://www.google.com", "https://www.youtube.com",
    "https://www.instagram.com", "https://www.facebook.com", "https://x.com", "https://www.linkedin.com",
    "https://www.apple.com", "https://www.microsoft.com", "https://www.amazon.com", "https://aws.amazon.com",
    "https://www.cloudflare.com", "https://www.reddit.com", "https://www.wikipedia.org", "https://www.netflix.com",
    "https://www.paypal.com", "https://stripe.com", "https://www.nytimes.com", "https://www.bbc.co.uk",
    "https://www.dropbox.com", "https://slack.com", "https://zoom.us", "https://www.notion.so",
    "https://www.figma.com", "https://open.spotify.com", "https://www.twitch.tv", "https://discord.com",
    "https://pypi.org", "https://www.docker.com", "https://ubuntu.com", "https://www.mozilla.org",
    "https://letsencrypt.org", "https://www.npmjs.com", "https://vercel.com", "https://www.netlify.com",
    "https://www.heroku.com", "https://www.digitalocean.com", "https://www.shopify.com", "https://www.airbnb.com",
    "https://www.booking.com", "https://www.ebay.com", "https://www.yahoo.com", "https://www.bing.com",
    "https://www.tumblr.com", "https://wordpress.com", "https://medium.com", "https://www.quora.com",
    "https://www.pinterest.com", "https://www.whatsapp.com", "https://telegram.org", "https://signal.org",
]


def probe_one(url: str, at: str) -> dict:
    started = time.perf_counter()
    try:
        audit = audit_mod.fetch_headers(url, timeout=15.0, now=at)
    except Exception as exc:  # 연결 거부·타임아웃·TLS 오류
        return {"url": url, "ok": False, "error": f"{type(exc).__name__}: {exc}"[:140]}
    elapsed = int((time.perf_counter() - started) * 1000)
    c = audit.counts()
    return {
        "url": url,
        "ok": True,
        "final_url": audit.source_url,
        "http_status": audit.http_status,
        "redirects": audit.redirects,
        "ms": elapsed,
        "headers": len(audit.hs.headers),
        "score": audit.score,
        "verdict": audit.verdict,
        "counts": c,
        "codes": sorted({f.id for f in audit.findings}),
        "csp_policies": audit.csp.policy_count,
        "csp_values": audit.csp.header_values,
        "csp_report_only": len(audit.csp.report_only),
        "hsts_present": audit.hsts.present,
        "hsts_max_age": audit.hsts.max_age,
        "hsts_include_subdomains": audit.hsts.include_subdomains,
        "hsts_preload": audit.hsts.preload,
        "cookie_count": len(audit.cookies),
        "set_cookie_values": audit.hs.get_all("set-cookie"),
        "xfo_present": bool(audit.facts.xfo_values),
        "nosniff": audit.facts.xcto_state == "nosniff",
        "referrer_present": bool(audit.facts.referrer_values),
        "permissions_present": bool(audit.facts.permissions_values),
        "coop_present": bool(audit.facts.coop_values),
        "cors_present": bool(audit.facts.acao_values),
    }


def main() -> int:
    at = datetime.now(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
    started = time.perf_counter()
    rows: list[dict] = []
    with cf.ThreadPoolExecutor(max_workers=10) as pool:
        futures = [pool.submit(probe_one, url, at) for url in HOSTS]
        for fut in cf.as_completed(futures):
            rows.append(fut.result())
    total_s = round(time.perf_counter() - started, 1)
    rows.sort(key=lambda r: HOSTS.index(r["url"]))
    ok = [r for r in rows if r["ok"]]
    failed = [r for r in rows if not r["ok"]]

    rule_counts: dict[str, int] = {}
    global_counts = {"block": 0, "warn": 0, "info": 0}
    verdicts = {"pass": 0, "warn": 0, "hold": 0}
    for r in ok:
        for code in r["codes"]:
            rule_counts[code] = rule_counts.get(code, 0) + 1
        for k in global_counts:
            global_counts[k] += r["counts"][k]
        verdicts[r["verdict"]] += 1

    def count(pred) -> int:
        return sum(1 for r in ok if pred(r))

    hook = {
        "hsts_present": count(lambda r: r["hsts_present"]),
        "hsts_maxage_ge_1y": count(lambda r: r["hsts_present"] and (r["hsts_max_age"] or 0) >= 31536000),
        "hsts_include_subdomains": count(lambda r: r["hsts_include_subdomains"]),
        "hsts_preload": count(lambda r: r["hsts_preload"]),
        "csp_present": count(lambda r: r["csp_policies"] > 0),
        "csp_unsafe_inline_script": count(lambda r: "csp-unsafe-inline-script" in r["codes"]),
        "csp_wildcard_script": count(lambda r: "csp-wildcard-script" in r["codes"]),
        "csp_unsafe_eval": count(lambda r: "csp-unsafe-eval" in r["codes"]),
        "xfo_or_frame_ancestors": count(lambda r: r["xfo_present"] or "frame-ancestors 'none'" in " ".join(r["csp_values"]).lower()),
        "nosniff": count(lambda r: r["nosniff"]),
        "referrer_present": count(lambda r: r["referrer_present"]),
        "permissions_present": count(lambda r: r["permissions_present"]),
        "coop_present": count(lambda r: r["coop_present"]),
        "cors_present": count(lambda r: r["cors_present"]),
        "cookies_total": sum(r["cookie_count"] for r in ok),
        "sites_with_cookies": count(lambda r: r["cookie_count"] > 0),
        "cookies_missing_secure": sum(1 for r in ok if "cookie-missing-secure" in r["codes"]),
        "cookies_session_missing_httponly": sum(
            1 for r in ok if "cookie-session-missing-httponly" in r["codes"]),
    }

    report = {
        "generated_at": at,
        "hosts_attempted": len(HOSTS),
        "hosts_ok": len(ok),
        "hosts_failed": len(failed),
        "failed": failed,
        "seconds": total_s,
        "ms_median": round(statistics.median(r["ms"] for r in ok), 1) if ok else None,
        "score": {"median": statistics.median(r["score"] for r in ok) if ok else None,
                  "min": min(r["score"] for r in ok) if ok else None,
                  "max": max(r["score"] for r in ok) if ok else None},
        "verdicts": verdicts,
        "total_findings": global_counts,
        "hook": hook,
        "rule_counts": dict(sorted(rule_counts.items(), key=lambda kv: (-kv[1], kv[0]))),
        "hosts": rows,
    }
    out = ROOT / "work" / "corpus-report.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = {k: report[k] for k in ("generated_at", "hosts_attempted", "hosts_ok", "hosts_failed",
                                      "seconds", "ms_median", "score", "verdicts", "total_findings")}
    summary["hook"] = hook
    summary["top_rules"] = list(report["rule_counts"].items())[:18]
    summary["failed"] = [f["url"] for f in failed]
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"\n{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
