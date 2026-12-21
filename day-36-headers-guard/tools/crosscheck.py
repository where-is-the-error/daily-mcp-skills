#!/usr/bin/env python3
"""독립 구현 대조 — 공개 사이트에서 실제로 받은 헤더로 두 라이브러리와 맞춰 본다.

    python3 tools/crosscheck.py            # work/crosscheck.json (work/corpus-report.json 필요)

1) CSP — PyPI `content-security-policy` 의 파서(`policy_list_from_string`)와
   정책 수·지시어 이름·지시어 토큰을 맞춰 본다.
2) Set-Cookie — 표준 라이브러리 `http.cookies.SimpleCookie` 와
   이름·Secure·HttpOnly·SameSite·Domain·Path·Max-Age 를 맞춰 본다.
"""

from __future__ import annotations

import json
import sys
from http.cookies import SimpleCookie
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from headers_guard.cookies import parse_cookie  # noqa: E402
from headers_guard.csp import analyze_csp  # noqa: E402

try:
    from content_security_policy.parse import policy_list_from_string
except Exception as exc:  # pragma: no cover
    policy_list_from_string = None
    CSP_IMPORT_ERROR = str(exc)
else:
    CSP_IMPORT_ERROR = None


def _norm_tokens(text: str) -> str:
    return " ".join(text.lower().split())


def library_directives(value: str):
    """(정책 목록) — 각 정책은 [(지시어 이름, 토큰 문자열)]."""
    policies = policy_list_from_string(value)
    out = []
    for policy in policies:
        directives = []
        for directive in policy.directives:
            text = str(directive).strip()
            parts = text.split(None, 1)
            name = parts[0].lower()
            tokens = _norm_tokens(parts[1]) if len(parts) > 1 else ""
            directives.append((name, tokens))
        out.append(directives)
    return out


def compare_csp(csp_values_list: list[list[str]]) -> dict:
    hosts = 0
    policies_ours = 0
    policies_lib = 0
    policies_matched = 0
    directive_checked = 0
    directive_matched = 0
    token_checked = 0
    token_matched = 0
    parse_errors = 0
    examples: list[dict] = []
    for values in csp_values_list:
        if not values:
            continue
        hosts += 1
        ours = analyze_csp(values)
        joined = ", ".join(vals for vals in values)
        try:
            lib_policies = library_directives(joined)
        except Exception as exc:
            parse_errors += 1
            if len(examples) < 6:
                examples.append({"kind": "library-parse-error", "error": f"{type(exc).__name__}: {exc}"[:160],
                                 "value": joined[:160]})
            continue
        policies_ours += len(ours.enforcing)
        policies_lib += len(lib_policies)
        if len(ours.enforcing) == len(lib_policies):
            policies_matched += len(lib_policies)
        for index, our_policy in enumerate(ours.enforcing):
            if index >= len(lib_policies):
                break
            lib_dirs = lib_policies[index]
            lib_map = {name: tokens for name, tokens in lib_dirs}
            our_names = our_policy.order
            lib_names = [name for name, _ in lib_dirs]
            if our_names == lib_names:
                directive_matched += len(our_names)
            directive_checked += max(len(our_names), len(lib_names))
            for name in our_names:
                if name not in lib_map:
                    continue
                our_tokens = _norm_tokens(" ".join(t.raw for t in our_policy.directives[name]))
                lib_tokens = lib_map[name]
                token_checked += 1
                if our_tokens == lib_tokens:
                    token_matched += 1
                elif len(examples) < 12:
                    examples.append({"kind": "token-diff", "directive": name,
                                     "ours": our_tokens[:140], "library": lib_tokens[:140]})
    return {
        "hosts_with_csp": hosts,
        "policies_ours": policies_ours,
        "policies_library": policies_lib,
        "policies_matched": policies_matched,
        "directives_checked": directive_checked,
        "directives_matched": directive_matched,
        "directive_token_lists_checked": token_checked,
        "directive_token_lists_matched": token_matched,
        "library_parse_errors": parse_errors,
        "examples": examples,
    }


def compare_cookies(set_cookie_lists: list[list[str]]) -> dict:
    total = 0
    compared = 0
    excluded = 0
    fields_checked = 0
    fields_matched = 0
    mismatches: list[dict] = []
    for values in set_cookie_lists:
        for raw in values:
            total += 1
            ours = parse_cookie(raw)
            jar = SimpleCookie()
            try:
                jar.load(raw)
            except Exception:
                excluded += 1
                continue
            if not jar:
                excluded += 1
                continue
            morsel = next(iter(jar.values()))
            compared += 1
            checks = {
                "name": (ours.name, morsel.key),
                "secure": (ours.secure, bool(morsel["secure"])),
                "httponly": (ours.httponly, bool(morsel["httponly"])),
                "samesite": (ours.samesite or "", (morsel["samesite"] or "").lower()),
                "domain": (ours.domain or "", morsel["domain"] or ""),
                "path": (ours.path or "", morsel["path"] or ""),
                "max-age": ("" if ours.max_age is None else str(ours.max_age), morsel["max-age"] or ""),
            }
            for field, (a, b) in checks.items():
                fields_checked += 1
                if a == b:
                    fields_matched += 1
                elif len(mismatches) < 12:
                    mismatches.append({"field": field, "ours": a, "stdlib": b, "raw_name": ours.name})
    return {
        "total_set_cookie_lines": total,
        "compared": compared,
        "excluded_stdlib_unparseable": excluded,
        "fields_checked": fields_checked,
        "fields_matched": fields_matched,
        "mismatches": mismatches,
    }


def main() -> int:
    corpus_path = ROOT / "work" / "corpus-report.json"
    if not corpus_path.exists():
        raise SystemExit("work/corpus-report.json 이 없습니다 — tools/corpus_probe.py 를 먼저 실행하세요")
    corpus = json.loads(corpus_path.read_text(encoding="utf-8"))
    ok = [r for r in corpus["hosts"] if r.get("ok")]
    csp_result = (compare_csp([r.get("csp_values", []) for r in ok])
                  if policy_list_from_string is not None
                  else {"error": f"content-security-policy 라이브러리 없음: {CSP_IMPORT_ERROR}"})
    cookie_result = compare_cookies([r.get("set_cookie_values", []) for r in ok])
    report = {
        "generated_at": corpus.get("generated_at"),
        "hosts": len(ok),
        "csp": csp_result,
        "cookies": cookie_result,
    }
    out = ROOT / "work" / "crosscheck.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "hosts"}, ensure_ascii=False, indent=2)[:4000])
    print(f"\n{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
