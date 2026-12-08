#!/usr/bin/env python3
"""실제 nginx 와 대조하는 실험실 — 해석기가 맞는지 요청을 보내 확인한다.

    NGINX_BIN=/usr/sbin/nginx python3 tools/nginx_lab.py

하는 일
1. 임시 prefix 에 nginx 설정을 쓰고 `nginx -t` 로 확인한다.
2. 같은 설정을 우리 `resolve()` 로 계산한다 — 어느 location, 무엇을 넘기는지.
3. nginx 를 띄우고 실제 요청을 보내 응답 본문·헤더와 견준다.
4. 맞은 수 / 전체를 세고 `work/lab-results.json` 에 남긴다.

프록시 대상은 이 스크립트가 띄우는 작은 HTTP 서버다 — 받은 경로를 그대로 돌려주므로
`proxy_pass` 의 URI 재작성을 눈으로 볼 수 있다.

한계: HTTP 만 본다(TLS 는 인증서가 필요해 규칙으로만 검사). `map`·`geo`·`limit_req`
는 계산하지 않는다. nginx 정규식은 PCRE, 우리는 Python `re` 다.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nginx_guard.model import load_model  # noqa: E402
from nginx_guard.resolver import Request, resolve  # noqa: E402

NGINX = os.environ.get("NGINX_BIN", shutil.which("nginx") or "")
WORK = ROOT / "work" / "lab"
PORT = int(os.environ.get("LAB_PORT", "18120"))
ADD_HEADER_STATUSES = {200, 201, 204, 206, 301, 302, 303, 304, 307, 308}


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


BACKEND_PORT = free_port()


class Echo(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        body = self.path.encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:  # noqa: D401
        pass


@dataclass
class Case:
    name: str
    config: str
    requests: list[tuple[str, str, str]]  # (path, host, 기대 설명)
    headers: bool = False
    files: dict[str, str] = field(default_factory=dict)


CASES: list[Case] = []


def case(name: str, body: str, requests: list[tuple[str, str, str]], files: dict[str, str] | None = None) -> None:
    CASES.append(Case(name, body, requests, files=files or {}))


def server(body: str, port: int = PORT, name: str = "t.test", extra: str = "") -> str:
    return f"server {{ listen {port}; server_name {name}; {extra} {body} }}"


case("exact-vs-prefix", server("""
    location = /exact { return 200 "exact"; }
    location /exact { return 200 "prefix"; }
    location / { return 200 "root"; }
"""), [("/exact", "t.test", "="), ("/exact/x", "t.test", "prefix"), ("/x", "t.test", "root")])

case("longest-prefix", server("""
    location /a/ { return 200 "a"; }
    location /a/b/ { return 200 "ab"; }
    location / { return 200 "root"; }
"""), [("/a/b/c", "t.test", "ab"), ("/a/x", "t.test", "a")])

case("regex-order", server("""
    location ~ \\.php$ { return 200 "php"; }
    location ~ ^/api/ { return 200 "api"; }
    location / { return 200 "root"; }
"""), [("/api/x.php", "t.test", "php 먼저"), ("/api/x", "t.test", "api")])

case("caret-suppresses-regex", server("""
    location ^~ /static/ { return 200 "static"; }
    location ~ \\.(png|css)$ { return 200 "asset"; }
    location / { return 200 "root"; }
"""), [("/static/a.png", "t.test", "^~"), ("/other/a.png", "t.test", "regex")])

case("nested-prefix", server("""
    location /a/ {
        location /a/b/ { return 200 "nested-b"; }
        return 200 "a";
    }
    location / { return 200 "root"; }
"""), [("/a/b/c", "t.test", "nested-b"), ("/a/x", "t.test", "a")])

case("nested-caret", server("""
    location ^~ /a/ {
        location /a/b/ { return 200 "nested-b"; }
        return 200 "a";
    }
    location ~ b { return 200 "regex-b"; }
"""), [("/a/b/c", "t.test", "중첩이 이긴다")])

case("case-sensitive-prefix", server("""
    location /API/ { return 200 "upper"; }
    location /api/ { return 200 "lower"; }
    location / { return 200 "root"; }
"""), [("/API/x", "t.test", "upper"), ("/api/x", "t.test", "lower")])

case("query-ignored", server("""
    location = /q { return 200 "q"; }
    location / { return 200 "root"; }
"""), [("/q?x=1", "t.test", "쿼리는 매치에 안 들어감")])

case("merge-slashes", server("""
    location = /a { return 200 "a"; }
    location / { return 200 "root"; }
"""), [("//a", "t.test", "// 하나로"), ("/x/./y", "t.test", "점 세그먼트")])

case("server-names", """
server { listen 18120 default_server; server_name _; return 200 "default"; }
server { listen 18120; server_name exact.test; return 200 "exact"; }
server { listen 18120; server_name *.wild.test; return 200 "wild"; }
server { listen 18120; server_name mail.*; return 200 "mailstar"; }
server { listen 18120; server_name ~^re[0-9]+\\.test$; return 200 "regex"; }
""".replace("18120", str(PORT)), [
    ("/", "EXACT.TEST", "exact"), ("/", "a.wild.test", "wild"),
    ("/", "wild.test", "default"), ("/", "mail.foo.com", "mailstar"),
    ("/", "re12.test", "regex"), ("/", "unknown.test", "default"),
])

case("proxy-trailing", server(f"""
    location /api/ {{ proxy_pass http://127.0.0.1:{BACKEND_PORT}/v1/; }}
    location /keep/ {{ proxy_pass http://127.0.0.1:{BACKEND_PORT}; }}
    location /noslash/ {{ proxy_pass http://127.0.0.1:{BACKEND_PORT}/v2; }}
    location /plain {{ proxy_pass http://127.0.0.1:{BACKEND_PORT}/v3/; }}
"""), [
    ("/api/users/1", "t.test", "prefix 치환"), ("/keep/users", "t.test", "URI 없음"),
    ("/noslash/users", "t.test", "슬래시 없음"), ("/plain/users", "t.test", "prefix /"),
])

case("try-files", server("""
    location /have { try_files $uri /fallback; }
    location /miss { try_files $uri =404; }
    location /named { try_files $uri @app; }
    location @app { return 200 "named"; }
    location /fallback { return 200 "fallback"; }
    location / { return 200 "root"; }
""", extra="root ROOTDIR;"), [
    ("/have/hello.txt", "t.test", "파일 있음"), ("/have/none.txt", "t.test", "fallback"),
    ("/miss/none.txt", "t.test", "=404"), ("/named/none.txt", "t.test", "named"),
], files={"have/hello.txt": "HELLO"})

case("static-root-alias", """
server {
    listen PORT;
    server_name t.test;
    root ROOTDIR/www;
    location /files/ { alias ROOTDIR/data/; }
    location /docs/ { root ROOTDIR/www; }
}
""".replace("PORT", str(PORT)), [
    ("/files/a.txt", "t.test", "alias"), ("/docs/a.txt", "t.test", "root"),
], files={"www/docs/a.txt": "ROOTFILE", "data/a.txt": "ALIASFILE"})

case("headers", """
server {
    listen PORT;
    server_name t.test;
    add_header X-Parent "p" always;
    error_page 404 /404.html;
    location /inherit { return 200 "ok"; }
    location /child { add_header X-Child "c" always; return 200 "ok"; }
    location /error { add_header X-Child "c" always; return 404 "no"; }
    location /noalways { add_header X-Child "c"; return 404 "no"; }
}
""".replace("PORT", str(PORT)), [
    ("/inherit", "t.test", "부모만"), ("/child", "t.test", "자식만"),
    ("/error", "t.test", "자식+always"), ("/noalways", "t.test", "404엔 없음"),
])

case("rewrite-if", server("""
    location /old { rewrite ^/old/(.*)$ /new/$1 last; }
    location /new/ { return 200 "new"; }
    location /if { if ($host = t.test) { return 200 "if-hit"; } return 200 "no"; }
    location / { return 200 "root"; }
"""), [("/old/a", "t.test", "rewrite last"), ("/if", "t.test", "if")])


def nginx_conf(body: str, rootdir: Path) -> str:
    return f"""
pid logs/nginx.pid;
error_log logs/error.log warn;
events {{ worker_connections 256; }}
http {{
    access_log off;
    client_body_temp_path logs/body;
    proxy_temp_path logs/proxy;
    fastcgi_temp_path logs/fastcgi;
    uwsgi_temp_path logs/uwsgi;
    scgi_temp_path logs/scgi;
    {body.replace("ROOTDIR", str(rootdir))}
}}
"""


def request(path: str, host: str) -> tuple[int, str, dict[str, str]]:
    result = subprocess.run(
        ["curl", "-s", "-o", "-", "-w", "\n%{http_code}", "-H", f"Host: {host}",
         f"http://127.0.0.1:{PORT}{path}"], capture_output=True, text=True, timeout=10)
    body, _, code = result.stdout.rpartition("\n")
    headers: dict[str, str] = {}
    head = subprocess.run(["curl", "-s", "-I", "-H", f"Host: {host}",
                           f"http://127.0.0.1:{PORT}{path}"], capture_output=True, text=True, timeout=10)
    for line in head.stdout.splitlines():
        if ":" in line and not line.startswith("HTTP/"):
            name, _, value = line.partition(":")
            headers[name.strip().lower()] = value.strip()
    return int(code or 0), body, headers


def predicted(resolution, case_files: dict[str, str]) -> tuple[str, int, set[str]]:
    """우리 해석이 말하는 응답 본문·상태·헤더 이름."""
    status = resolution.status or 200
    if resolution.error:
        return f"ERROR {resolution.error}", 500, set()
    if resolution.handler == "return":
        answer = resolution.target or ""
    elif resolution.handler == "proxy":
        answer = resolution.uri
    elif resolution.handler == "static":
        path = Path(resolution.target)
        if path.is_file():
            answer = path.read_text()
        else:
            answer, status = "404", 404
    elif resolution.handler == "named":
        answer = resolution.target
    elif resolution.handler == "try_files":
        answer = resolution.target
    else:
        answer, status = "404", 404
    names = {
        name.lower() for name, _value, _source, always in resolution.headers
        if always or status in ADD_HEADER_STATUSES
    }
    return answer, status, names


def run_case(case_item: Case) -> list[dict]:
    folder = WORK / case_item.name
    if folder.exists():
        shutil.rmtree(folder)
    for sub in ("logs/body", "logs/proxy", "logs/fastcgi", "logs/uwsgi", "logs/scgi"):
        (folder / sub).mkdir(parents=True)
    for name, content in case_item.files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    (folder / "nginx.conf").write_text(nginx_conf(case_item.config, folder))
    check = subprocess.run([NGINX, "-p", str(folder), "-c", "nginx.conf", "-t"],
                           capture_output=True, text=True)
    if check.returncode != 0:
        return [{"case": case_item.name, "request": "-", "ok": False,
                 "detail": check.stderr.strip().splitlines()[-1]}]
    start = subprocess.run([NGINX, "-p", str(folder), "-c", "nginx.conf"], capture_output=True, text=True)
    time.sleep(0.25)
    out = []
    try:
        model = load_model(folder / "nginx.conf")
        for path, host, note in case_item.requests:
            resolution = resolve(model, Request(uri=path, host=host, port=PORT), root_dir=str(folder))
            want, want_status, want_headers = predicted(resolution, case_item.files)
            code, body, headers = request(path, host)
            ok = code == want_status and (want_status != 200 or body.strip() == want.strip())
            if case_item.name == "headers":
                got = {name for name in headers if name.startswith("x-")}
                ok = ok and got == want_headers
            out.append({"case": case_item.name, "request": f"{host}{path}", "ok": ok, "note": note,
                        "predicted": want[:80], "actual": body.strip()[:80],
                        "predicted_headers": sorted(want_headers),
                        "actual_headers": sorted(n for n in headers if n.startswith("x-"))})
    finally:
        subprocess.run([NGINX, "-p", str(folder), "-c", "nginx.conf", "-s", "stop"],
                       capture_output=True)
    return out


def main() -> int:
    if not NGINX:
        print("nginx 바이너리가 없습니다 — NGINX_BIN 을 지정하세요", file=sys.stderr)
        return 2
    WORK.mkdir(parents=True, exist_ok=True)
    backend = HTTPServer(("127.0.0.1", BACKEND_PORT), Echo)
    threading.Thread(target=backend.serve_forever, daemon=True).start()
    results: list[dict] = []
    try:
        for item in CASES:
            results.extend(run_case(item))
    finally:
        backend.shutdown()
    passed = sum(1 for row in results if row["ok"])
    for row in results:
        mark = "✓" if row["ok"] else "✗"
        print(f"{mark} {row['case']:<22} {row['request']:<28} "
              f"예측 {row.get('predicted', '')!r:<34} 실제 {row.get('actual', '')!r}")
        if row.get("predicted_headers") or row.get("actual_headers"):
            print(f"    헤더 예측 {row['predicted_headers']} 실제 {row['actual_headers']}")
    print(f"\nnginx {subprocess.run([NGINX, '-v'], capture_output=True, text=True).stderr.strip()}")
    print(f"맞은 요청 {passed}/{len(results)}")
    (ROOT / "work" / "lab-results.json").write_text(
        json.dumps({"nginx": subprocess.run([NGINX, "-v"], capture_output=True, text=True).stderr.strip(),
                    "passed": passed, "total": len(results), "cases": results},
                   ensure_ascii=False, indent=2))
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
