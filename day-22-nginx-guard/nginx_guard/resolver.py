"""요청 하나가 실제로 어디로 가는지 계산한다.

nginx 의 location 선택은 "먼저 나온 것"이 아니라 **종류와 길이**로 정해진다.

1. `=` 정확히 일치
2. 가장 긴 prefix. 그 prefix 가 `^~` 면 정규식은 보지 않는다
3. 정규식(`~`, `~*`)을 **설정에 쓴 순서대로** — 처음 맞는 것
4. 아니면 2의 prefix
5. prefix 안에 중첩 location 이 있으면 그 안에서 1~4를 다시

server 선택도 비슷하다: 정확한 이름 > `*.example.com` > `mail.*` > 정규식 >
`default_server` > 그 포트의 첫 server.

이 파일은 그 규칙을 **계산**하고, 왜 그렇게 골랐는지(`trace`)를 남긴다.
문서만 보고 쓴 규칙이 아니라 실제 nginx 1.26.3 에 같은 요청을 보내 대조했다
(`tools/nginx_lab.py`, README 의 실측 표).
"""

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit

from .model import Directive, Location, Model, Server, Upstream

HTTP_METHODS = {"GET", "HEAD", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "TRACE", "CONNECT"}


@dataclass
class Request:
    uri: str = "/"
    host: str = ""
    method: str = "GET"
    port: int | None = None
    scheme: str = "http"
    headers: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.uri.startswith("/"):
            self.uri = "/" + self.uri
        if self.port is None:
            self.port = 443 if self.scheme == "https" else 80

    @property
    def path(self) -> str:
        return self.uri.split("?", 1)[0]

    @property
    def query(self) -> str:
        return self.uri.split("?", 1)[1] if "?" in self.uri else ""

    @property
    def hostname(self) -> str:
        host = self.host.strip().lower()
        if host.startswith("["):
            return host.split("]", 1)[0] + "]"
        return host.rsplit(":", 1)[0] if ":" in host else host


@dataclass
class Candidate:
    label: str
    matched: bool
    reason: str
    score: int = 0


@dataclass
class Resolution:
    request: Request
    server: Server | None = None
    location: Location | None = None
    handler: str = "none"
    status: int | None = None
    target: str = ""
    uri: str = "/"
    upstream: Upstream | None = None
    headers: list[tuple[str, str, str, bool]] = field(default_factory=list)
    proxy_headers: list[tuple[str, str, str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    server_trace: list[Candidate] = field(default_factory=list)
    location_trace: list[Candidate] = field(default_factory=list)
    error: str = ""
    rewrites: list[str] = field(default_factory=list)

    @property
    def chain(self) -> list[str]:
        if not self.location:
            return []
        return [loc.short for loc in self.location.chain()]

    def describe(self) -> str:
        if self.error:
            return f"설정 오류: {self.error}"
        if not self.server:
            return "맞는 server 없음"
        place = self.location.short if self.location else "(location 없음)"
        if self.handler == "proxy":
            return f"{place} → {self.target}"
        if self.handler == "static":
            return f"{place} → 파일 {self.target}"
        if self.handler == "return":
            return f"{place} → return {self.status}"
        if self.handler == "try_files":
            return f"{place} → try_files {self.target}"
        return f"{place} → {self.handler}"


def normalize_uri(uri: str) -> str:
    """nginx 가 location 을 고르기 전에 하는 최소 정규화.

    퍼센트 디코드 → `//` 합치기 → `.`/`..` 해소. 대소문자는 건드리지 않는다
    (nginx 는 URI 를 대소문자 구분해 비교하고, 파일 시스템이 결정한다).
    """
    if "?" in uri:
        path, query = uri.split("?", 1)
        suffix = "?" + query
    else:
        path, suffix = uri, ""
    try:
        path = unquote(path)
    except Exception:  # pragma: no cover - 깨진 퍼센트 인코딩
        pass
    path = re.sub(r"/{2,}", "/", path)
    if not path.startswith("/"):
        path = "/" + path
    trailing = path.endswith("/") and path != "/"
    path = posixpath.normpath(path)
    if path == ".":
        path = "/"
    if trailing and path != "/":
        path += "/"
    return path + suffix


# ------------------------------------------------------------------ server 선택

def _wildcard_prefix_score(pattern: str, host: str) -> int:
    """`*.example.com` — 점을 포함한 접미사. 긴 것이 이긴다. 맨 도메인은 안 맞는다."""
    if not pattern.startswith("*."):
        return -1
    suffix = pattern[1:]  # .example.com
    return len(suffix) if host.endswith(suffix) and len(host) > len(suffix) else -1


def _wildcard_suffix_score(pattern: str, host: str) -> int:
    """`mail.*` — 점을 포함한 접두사."""
    if not pattern.endswith(".*"):
        return -1
    prefix = pattern[:-1]  # mail.
    return len(prefix) if host.startswith(prefix) and len(host) > len(prefix) else -1


def match_server(model: Model, request: Request) -> tuple[Server | None, list[Candidate]]:
    port = request.port or 80
    servers = model.servers_on(port)
    trace: list[Candidate] = []
    if not servers:
        return None, trace
    host = request.hostname
    best: tuple[int, int, str, Server] | None = None
    for index, server in enumerate(servers):
        for name in server.names:
            low = name.lower()
            score, reason = -1, ""
            if low == host and low not in ("", "_"):
                score, reason = 10_000 + len(low), "정확한 이름"
            elif low.startswith("~"):
                try:
                    if re.search(low[1:], host, re.IGNORECASE):
                        score, reason = 1_000, "정규식 이름"
                except re.error:
                    pass
            else:
                prefix_score = _wildcard_prefix_score(low, host)
                suffix_score = _wildcard_suffix_score(low, host)
                if prefix_score >= 0:
                    score, reason = 2_000 + prefix_score, "`*.` 와일드카드"
                elif suffix_score >= 0:
                    score, reason = 1_500 + suffix_score, "`.*` 와일드카드"
            if score >= 0:
                trace.append(Candidate(name, True, reason, score))
                key = (score, -index, server.label, server)
                if best is None or key[:1] > best[:1]:
                    best = (score, index, name, server)
            else:
                trace.append(Candidate(name or "(빈 이름)", False, "불일치", 0))
    if best is not None:
        return best[3], trace
    default = model.default_server(port)
    if default is not None:
        trace.append(Candidate(default.label, True, "default_server", 1))
        return default, trace
    trace.append(Candidate(servers[0].label, True, "그 포트의 첫 server", 0))
    return servers[0], trace


# ------------------------------------------------------------------ location 선택

def _regex_match(pattern: str, uri: str, insensitive: bool) -> bool:
    try:
        return re.search(pattern, uri, re.IGNORECASE if insensitive else 0) is not None
    except re.error:
        return False


def match_location(locations: list[Location], uri: str) -> tuple[Location | None, list[Candidate]]:
    """한 층(層)에서 location 하나를 고른다 — nginx 알고리즘 그대로."""
    trace: list[Candidate] = []
    if not locations:
        return None, trace
    for loc in locations:
        if loc.modifier == "=" and loc.pattern == uri:
            trace.append(Candidate(loc.short, True, "정확히 일치 `=`", 10_000))
            return loc, trace
        if loc.modifier == "=":
            trace.append(Candidate(loc.short, False, "정확히 일치 아님", 0))
    prefixes = [loc for loc in locations if loc.modifier in ("", "^~") and uri.startswith(loc.pattern)]
    best = max(prefixes, key=lambda loc: len(loc.pattern), default=None) if prefixes else None
    for loc in locations:
        if loc.modifier in ("", "^~"):
            trace.append(Candidate(loc.short, loc is best, "긴 prefix" if loc is best else "더 짧음",
                                   len(loc.pattern) if uri.startswith(loc.pattern) else 0))
    if best is not None and best.modifier == "^~":
        if best.children:
            nested, nested_trace = match_location(best.children, uri)
            trace.extend(nested_trace)
            if nested is not None:
                return nested, trace
        return best, trace
    for loc in locations:
        if loc.modifier in ("~", "~*"):
            hit = _regex_match(loc.pattern, uri, loc.modifier == "~*")
            trace.append(Candidate(loc.short, hit, "정규식 순서", 0))
            if hit:
                return loc, trace
    if best is not None:
        if best.children:
            nested, nested_trace = match_location(best.children, uri)
            trace.extend(nested_trace)
            if nested is not None:
                return nested, trace
        return best, trace
    return None, trace


# ------------------------------------------------------------------ rewrite / if

_VAR_RE = re.compile(r"\$(?:\{(\w+)\}|(\w+))")


def _vars(request: Request, uri: str, location: Location | None) -> dict[str, str]:
    path, _, query = uri.partition("?")
    return {
        "uri": path, "document_uri": path, "request_uri": request.uri, "args": query,
        "query_string": query, "host": request.hostname, "http_host": request.host,
        "scheme": request.scheme, "request_method": request.method,
        "server_port": str(request.port or 80), "is_args": "?" if query else "",
    }


def expand(text: str, variables: dict[str, str]) -> tuple[str, list[str]]:
    unknown: list[str] = []

    def replace(match: re.Match[str]) -> str:
        name = match.group(1) or match.group(2)
        if name in variables:
            return variables[name]
        if name.isdigit():
            return ""  # 정규식 캡처 — 호출 쪽에서 이미 바꿨다
        unknown.append(name)
        return match.group(0)

    return _VAR_RE.sub(replace, text), unknown


def _condition_holds(condition: str, variables: dict[str, str]) -> tuple[bool | None, str]:
    cond = condition.strip()
    if cond.startswith("(") and cond.endswith(")"):
        cond = cond[1:-1].strip()
    match = re.match(r"^(\S+)\s*(=|!=|~\*|~|!~\*|!~)\s*(.+)$", cond)
    if not match:
        return None, f"조건을 계산하지 못했습니다: {condition}"
    left, op, right = match.groups()
    value, unknown = expand(left, variables)
    right = right.strip().strip('"').strip("'")
    if unknown:
        return None, f"모르는 변수 {', '.join('$' + u for u in unknown)}"
    if op == "=":
        return value == right, ""
    if op == "!=":
        return value != right, ""
    insensitive = op.endswith("*")
    negate = op.startswith("!")
    try:
        hit = re.search(right, value, re.IGNORECASE if insensitive else 0) is not None
    except re.error:
        return None, f"정규식을 읽지 못했습니다: {right}"
    return (not hit) if negate else hit, ""


def _rewrite_phase(directives: list[Directive], request: Request, uri: str,
                   location: Location | None, notes: list[str],
                   applied: list[str]) -> tuple[str, str | None, int | None, str]:
    """한 층의 rewrite/return/if 를 순서대로.

    돌려주는 것: (새 uri, 'last'|'break'|'redirect'|None, return 상태코드|None, 본문/주소)
    """
    variables = _vars(request, uri, location)
    for directive in directives:
        if directive.name == "return" and directive.args:
            code_text = directive.args[0]
            try:
                code = int(code_text)
            except ValueError:
                notes.append(f"{directive.where()}: return 값 `{code_text}` 을 해석하지 못했습니다")
                continue
            body = directive.args[1] if len(directive.args) > 1 else ""
            return uri, None, code, body
        if directive.name == "if" and directive.block is not None:
            holds, why = _condition_holds(" ".join(directive.args), variables)
            if holds is None:
                notes.append(f"{directive.where()}: if — {why}")
                continue
            if holds:
                new_uri, flag, code, body = _rewrite_phase(directive.block, request, uri, location, notes, applied)
                if code is not None:
                    return new_uri, flag, code, body
                if flag:
                    return new_uri, flag, None, ""
                uri = new_uri
        if directive.name == "rewrite" and len(directive.args) >= 2:
            pattern, replacement = directive.args[0], directive.args[1]
            flag = directive.args[2] if len(directive.args) > 2 else ""
            path, _, query = uri.partition("?")
            try:
                match = re.search(pattern, path)
            except re.error:
                notes.append(f"{directive.where()}: 정규식을 읽지 못했습니다 `{pattern}`")
                continue
            if not match:
                continue
            target = replacement
            for index in range(1, 10):
                target = target.replace(f"${index}", match.group(index) if index <= (match.lastindex or 0) else "")
            target, unknown = expand(target, variables)
            if unknown:
                notes.append(f"{directive.where()}: rewrite 에 모르는 변수 {', '.join('$' + u for u in unknown)}")
            if query and "?" not in target:
                target = f"{target}?{query}"
            applied.append(f"{directive.where()}: {path} → {target}" + (f" ({flag})" if flag else ""))
            if flag in ("redirect", "permanent"):
                return target, "redirect", 301 if flag == "permanent" else 302, target
            uri = target
            if flag == "last":
                return uri, "last", None, ""
            if flag == "break":
                return uri, "break", None, ""
    return uri, None, None, ""


# ------------------------------------------------------------------ handler

def _root_of(location: Location, server: Server) -> str:
    return location.one("root") or server.one("root") or "/usr/share/nginx/html"


def _join_root(root: str, uri: str, alias: str | None, prefix: str) -> str:
    if alias:
        tail = uri[len(prefix):] if uri.startswith(prefix) else uri
        base = alias.rstrip("/") if alias.endswith("/") else alias
        return posixpath.join(base, tail.lstrip("/")) if tail else base
    return posixpath.join(root, uri.lstrip("/"))


def _exists(path: str, is_dir: bool, root_dir: str | None) -> bool | None:
    if root_dir is None:
        return None
    import os
    real = path if os.path.isabs(path) else os.path.join(root_dir, path.lstrip("/"))
    return os.path.isdir(real) if is_dir else os.path.isfile(real)


def _proxy_parts(arg: str) -> tuple[str, str]:
    """`http://backend/v1/` → (`http://backend`, `/v1/`). URI 부분이 없으면 빈 문자열."""
    match = re.match(r"^([a-zA-Z][\w+.-]*://[^/]*)(.*)$", arg)
    if not match:
        return arg, ""
    return match.group(1), match.group(2)


def _proxy_target(arg: str, location: Location | None) -> tuple[str | None, str, str]:
    """(URL, 에러, 안내) — proxy_pass 의 URI 재작성 규칙."""
    base, rest = _proxy_parts(arg)
    has_uri = rest.startswith("/") or rest.startswith("?")
    try:
        parts = urlsplit(arg)
    except ValueError:
        return None, f"proxy_pass 주소를 읽지 못했습니다: {arg}", ""
    if not parts.scheme or not parts.netloc:
        return None, f"proxy_pass 에 scheme/host 가 없습니다: {arg}", ""
    if not has_uri:
        return arg, "", ""
    if location is not None and location.modifier in ("~", "~*"):
        return None, ("정규식 location 안의 proxy_pass 에는 URI 부분을 쓸 수 없습니다 "
                      "(nginx 기동 실패: \"proxy_pass\" cannot have URI part in location given by regular expression)"), ""
    if location is None:
        return None, "location 밖에서는 proxy_pass URI 재작성이 정의되지 않습니다", ""
    prefix = location.pattern
    if not prefix.endswith("/") and rest.endswith("/"):
        return arg, "", "prefix 가 `/` 로 끝나지 않아 치환 결과가 예상과 다를 수 있습니다"
    return arg, "", ""


def _apply_proxy_uri(arg: str, uri: str, location: Location | None) -> str:
    if location is None:
        return uri
    _, rest = _proxy_parts(arg)
    if not (rest.startswith("/") or rest.startswith("?")):
        return uri
    tail = uri[len(location.pattern):] if uri.startswith(location.pattern) else uri
    tail_path, _, tail_query = tail.partition("?")
    path, _, rest_query = rest.partition("?")
    new_path = path + tail_path
    query = rest_query or tail_query
    return new_path + (("?" + query) if query else "")


def _effective_headers(location: Location) -> list[tuple[str, str, str, bool]]:
    """add_header 상속 — 자식 층에 하나라도 있으면 부모 것은 전부 사라진다."""
    found = location.effective("add_header")
    source = location.inherited_from("add_header")
    out: list[tuple[str, str, str, bool]] = []
    for directive in found:
        if len(directive.args) < 2:
            continue
        name, value = directive.args[0], directive.args[1]
        always = len(directive.args) > 2 and directive.args[2] == "always"
        out.append((name, value, source, always))
    return out


def _effective_proxy_headers(location: Location) -> list[tuple[str, str, str]]:
    found = location.effective("proxy_set_header")
    source = location.inherited_from("proxy_set_header")
    return [(d.args[0], d.args[1] if len(d.args) > 1 else "", source)
            for d in found if len(d.args) >= 2]


def resolve(model: Model, request: Request, root_dir: str | None = None,
            max_hops: int = 8, _seen: frozenset[str] = frozenset()) -> Resolution:
    request.uri = normalize_uri(request.uri)
    resolution = Resolution(request)
    server, trace = match_server(model, request)
    resolution.server_trace = trace
    if server is None:
        resolution.error = f"포트 {request.port} 에 listen 하는 server 가 없습니다"
        return resolution
    resolution.server = server
    uri = request.uri
    location: Location | None = None
    notes: list[str] = []
    for _ in range(max_hops):
        variables = _vars(request, uri, location)
        server_uri, flag, code, body = _rewrite_phase(server.directives, request, uri, None, notes, resolution.rewrites)
        if code is not None:
            resolution.handler, resolution.status, resolution.uri = "return", code, server_uri
            resolution.target = body
            resolution.location = None
            resolution.notes = notes
            return resolution
        if flag == "last":
            uri = server_uri
            location = None
        elif flag == "break":
            uri = server_uri
        elif server_uri != uri:
            uri = server_uri
        location, loc_trace = match_location(server.locations, uri.split("?", 1)[0])
        resolution.location_trace = loc_trace
        resolution.location = location
        if location is None:
            resolution.uri = uri
            resolution.notes = notes
            resolution.handler = "none"
            if server.own("return"):
                resolution.handler = "return"
                args = server.own("return")[-1].args
                try:
                    resolution.status = int(args[0])
                except (IndexError, ValueError):
                    pass
            else:
                root = server.one("root") or "/usr/share/nginx/html"
                alias = server.one("alias")
                path = _join_root(root, uri.split("?")[0], alias, "/")
                resolution.handler = "static"
                resolution.target = path
                resolution.headers = []
                resolution.notes.append("맞는 location 이 없어 server 의 root 로 정적 처리합니다")
            return resolution
        # location 안의 rewrite·return 은 **고른 location 자신의 것만** 실행된다.
        # 부모 location 의 rewrite 는 중첩 location 이 골라지면 실행되지 않는다 (nginx 1.26.3 확인).
        location_uri = uri
        restart = False
        location_uri, level_flag, level_code, level_body = _rewrite_phase(
            location.directives, request, location_uri, location, notes, resolution.rewrites)
        if level_code is not None:
            resolution.handler, resolution.status = "return", level_code
            resolution.target = level_body
            resolution.uri = location_uri
            resolution.headers = _effective_headers(location)
            resolution.notes = notes
            return resolution
        if level_flag == "last":
            uri = location_uri
            restart = True
        elif level_flag == "redirect":
            resolution.handler, resolution.status, resolution.target = "return", level_code, location_uri
            resolution.uri = location_uri
            resolution.headers = _effective_headers(location)
            resolution.notes = notes
            return resolution
        else:
            uri = location_uri
        if restart:
            continue
        break
    resolution.uri = uri
    resolution.notes = notes
    if location is None:
        resolution.handler = "none"
        return resolution

    handlers = [d for d in location.directives if d.name in
                ("return", "proxy_pass", "fastcgi_pass", "uwsgi_pass", "scgi_pass",
                 "grpc_pass", "try_files", "root", "alias")]
    if not handlers:
        # 상위 location 의 handler 를 물려받는다 (proxy_pass 는 상속되지 않지만 root 는 그렇다)
        root = location.one("root")
        alias = location.one("alias")
        if root or alias or True:
            index = location.effective("index")
            indexes = index[0].args if index else ["index.html"]
            path = _join_root(_root_of(location, server), uri.split("?")[0], alias, location.pattern)
            if uri.split("?")[0].endswith("/"):
                chosen = indexes[0] if indexes else "index.html"
                existing = None
                for candidate in indexes:
                    exists = _exists(posixpath.join(path, candidate), False, root_dir)
                    if exists:
                        chosen = candidate
                        break
                    if exists is None:
                        chosen = candidate
                        break
                path = posixpath.join(path, chosen)
            resolution.handler = "static"
            resolution.target = path
            resolution.headers = _effective_headers(location)
            resolution.proxy_headers = _effective_proxy_headers(location)
            resolution.notes.append("handler 지시어가 없어 정적 파일로 처리합니다")
            return resolution

    for directive in handlers:
        if directive.name == "return":
            try:
                resolution.status = int(directive.args[0])
            except (IndexError, ValueError):
                resolution.notes.append(f"{directive.where()}: return 코드를 읽지 못했습니다")
                resolution.handler = "return"
                return resolution
            resolution.handler = "return"
            if len(directive.args) > 1:
                resolution.target = directive.args[1]
                if resolution.status in (301, 302, 303, 307, 308):
                    resolution.target = directive.args[1]
            resolution.headers = _effective_headers(location)
            return resolution
        if directive.name == "proxy_pass":
            resolution.handler = "proxy"
            if not directive.args:
                resolution.error = "proxy_pass 에 주소가 없습니다"
                return resolution
            arg, unknown = expand(directive.args[0], _vars(request, uri, location))
            if unknown:
                resolution.notes.append("proxy_pass 의 변수 " + ", ".join("$" + u for u in unknown)
                                        + " — 저장소 DNS·런타임 값을 모릅니다")
            url, error, hint = _proxy_target(arg, location)
            if error:
                resolution.error = error
                return resolution
            if hint:
                resolution.notes.append(hint)
            resolution.target = (url or arg)
            upstream_name = urlsplit(url or arg).hostname or ""
            resolution.upstream = model.upstream(upstream_name)
            resolution.uri = _apply_proxy_uri(url or arg, uri, location)
            if resolution.upstream is None and "." not in upstream_name and upstream_name not in ("localhost",):
                resolution.notes.append(f"`{upstream_name}` 은 upstream 블록에 없습니다 — DNS 로 풀립니다")
            resolution.headers = _effective_headers(location)
            resolution.proxy_headers = _effective_proxy_headers(location)
            return resolution
        if directive.name in ("fastcgi_pass", "uwsgi_pass", "scgi_pass", "grpc_pass"):
            resolution.handler = directive.name.replace("_pass", "")
            resolution.target = directive.args[0] if directive.args else ""
            resolution.headers = _effective_headers(location)
            return resolution
        if directive.name == "try_files" and directive.args:
            resolution.handler = "try_files"
            root = _root_of(location, server)
            items = directive.args[:-1]
            last = directive.args[-1]
            resolution.target = " ".join(directive.args)
            for item in items:
                value, unknown = expand(item, _vars(request, uri, location))
                if unknown:
                    resolution.notes.append(f"try_files 의 변수 {', '.join('$' + u for u in unknown)} 를 모릅니다")
                    continue
                is_dir = value.endswith("/")
                path = posixpath.join(root, value.lstrip("/"))
                exists = _exists(path, is_dir, root_dir)
                if exists:
                    resolution.target = path
                    resolution.handler = "static"
                    resolution.headers = _effective_headers(location)
                    return resolution
            if last.startswith("="):
                try:
                    resolution.status = int(last[1:])
                except ValueError:
                    resolution.status = 404
                resolution.handler = "return"
                resolution.target = ""
            elif last.startswith("@"):
                named = server.named_location(last)
                resolution.notes.append(f"try_files 마지막 → named location `{last}`")
                if named is None:
                    resolution.error = f"named location `{last}` 이 없습니다"
                    return resolution
                resolution.location = named
                resolution.headers = _effective_headers(named)
                resolution.target = named.short
                resolution.handler = "named"
                for inner in named.directives:
                    if inner.name == "return" and inner.args:
                        try:
                            resolution.status = int(inner.args[0])
                        except ValueError:
                            continue
                        resolution.handler = "return"
                        resolution.target = inner.args[1] if len(inner.args) > 1 else ""
                        return resolution
                    if inner.name == "proxy_pass" and inner.args:
                        resolution.handler = "proxy"
                        resolution.target = inner.args[0]
                        resolution.uri = uri
                        return resolution
                return resolution
            else:
                resolution.notes.append(f"try_files 마지막 → 내부 리디렉션 `{last}`")
                resolution.handler = "try_files"
                resolution.target = last
                if root_dir is None:
                    resolution.notes.append("root 폴더를 주지 않아 파일 존재를 모릅니다 — 내부 리디렉션은 여기서 멈춥니다")
                    return resolution
                if last in _seen or max_hops <= 1:
                    resolution.notes.append("내부 리디렉션이 반복됩니다 — nginx 는 10바퀴 뒤 500 을 냅니다")
                    return resolution
                inner = resolve(model, Request(uri=last, host=request.host, method=request.method,
                                               port=request.port, scheme=request.scheme),
                                root_dir=root_dir, max_hops=max_hops - 1, _seen=_seen | {uri})
                resolution.handler = inner.handler
                resolution.status = inner.status
                resolution.target = inner.target
                resolution.uri = inner.uri
                resolution.location = inner.location
                resolution.headers = inner.headers
                resolution.notes.extend(inner.notes)
                return resolution
            resolution.headers = _effective_headers(location)
            return resolution
        if directive.name in ("root", "alias"):
            path = _join_root(_root_of(location, server), uri.split("?")[0],
                              directive.args[0] if directive.name == "alias" and directive.args else None,
                              location.pattern)
            resolution.handler = "static"
            resolution.target = path
            resolution.headers = _effective_headers(location)
            return resolution
    resolution.headers = _effective_headers(location)
    return resolution
