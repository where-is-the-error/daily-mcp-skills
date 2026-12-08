"""설정 트리를 nginx 의 문맥(層)으로 해석한다.

`http` → `server` → `location` → (중첩 `location`), 그리고 `upstream`·`map`.
지시어의 **상속 규칙**도 여기서 다룬다. nginx 는 배열형 지시어(`add_header`,
`proxy_set_header`, `proxy_set_header`)를 "자식 층에 하나라도 있으면 부모 것을 전부
버리는" 방식으로 물려준다. 이 도구의 `header_flow`·규칙 검사가 그 규칙 위에 서 있다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .parser import ConfigFile, Directive, Include, Loaded, ParseError, load

HTTP_ONLY = {"http"}
SERVER_ONLY = {"server"}
LOCATION_MODIFIERS = ("=", "^~", "~*", "~", "@")
LISTEN_FLAGS = {"ssl", "http2", "http3", "quic", "default_server", "default", "reuseport",
                "proxy_protocol", "deferred", "bind", "backlog", "rcvbuf", "sndbuf",
                "accept_filter", "setfib", "fastopen", "so_keepalive", "ipv6only", "spdy"}


@dataclass
class Listen:
    address: str = "*"
    port: int = 80
    ssl: bool = False
    http2: bool = False
    default_server: bool = False
    unix: str = ""
    raw: str = ""
    file: str = ""
    line: int = 0

    @property
    def key(self) -> tuple[str, int]:
        return (self.unix or self.address, self.port)

    @property
    def label(self) -> str:
        if self.unix:
            return f"unix:{self.unix}"
        return f"{self.address}:{self.port}"


def parse_listen(directive: Directive) -> Listen:
    args = list(directive.args)
    flags = {a.split("=", 1)[0] for a in args[1:]}
    target = args[0] if args else "80"
    listen = Listen(ssl="ssl" in flags, http2="http2" in flags,
                    default_server=bool({"default_server", "default"} & flags),
                    raw=" ".join(args), file=directive.file, line=directive.line)
    if target.startswith("unix:"):
        listen.unix = target[5:]
        listen.port = 0
        return listen
    port_match = re.search(r":(\d+)$", target)
    if port_match:
        listen.port = int(port_match.group(1))
        listen.address = target[: port_match.start()] or "*"
    elif target.isdigit():
        listen.port = int(target)
        listen.address = "*"
    else:
        listen.address = target
        listen.port = 443 if listen.ssl else 80
    listen.address = listen.address.strip("[]") or "*"
    return listen


@dataclass
class Location:
    modifier: str
    pattern: str
    directives: list[Directive] = field(default_factory=list)
    children: list["Location"] = field(default_factory=list)
    parent: "Location | None" = None
    server: "Server | None" = None
    file: str = ""
    line: int = 0

    @property
    def kind(self) -> str:
        return {"": "prefix", "=": "exact", "^~": "prefix-noregex", "~": "regex",
                "~*": "regex-ci", "@": "named"}.get(self.modifier, "prefix")

    @property
    def label(self) -> str:
        return f"location {self.modifier + ' ' if self.modifier else ''}{self.pattern}"

    @property
    def short(self) -> str:
        if self.modifier in ("=", "^~", "@"):
            return f"{self.modifier} {self.pattern}"
        if self.modifier in ("~", "~*"):
            return f"{self.modifier}{self.pattern}"
        return self.pattern

    def chain(self) -> list["Location"]:
        out: list[Location] = []
        node: Location | None = self
        while node is not None:
            out.append(node)
            node = node.parent
        return list(reversed(out))

    def own(self, name: str) -> list[Directive]:
        return [d for d in self.directives if d.name == name]

    def effective(self, name: str) -> list[Directive]:
        """가장 가까운 층에 하나라도 있으면 그 층 것만 — nginx 의 배열형 상속."""
        for level in reversed(self.chain()):
            found = level.own(name)
            if found:
                return found
        if self.server is not None:
            found = [d for d in self.server.directives if d.name == name]
            if found:
                return found
            http = self.server.http_directives
            return [d for d in http if d.name == name]
        return []

    def one(self, name: str, default: str | None = None) -> str | None:
        found = self.effective(name)
        if found and found[-1].args:
            return found[-1].args[0]
        return default

    def inherited_from(self, name: str) -> str:
        """`add_header` 가 실제로 어느 층에서 왔는지 — header_flow 표시용."""
        for level in reversed(self.chain()):
            if level.own(name):
                return level.label
        if self.server is not None:
            if [d for d in self.server.directives if d.name == name]:
                return "server"
            if [d for d in self.server.http_directives if d.name == name]:
                return "http"
        return ""


@dataclass
class Server:
    directives: list[Directive]
    listens: list[Listen] = field(default_factory=list)
    names: list[str] = field(default_factory=list)
    locations: list[Location] = field(default_factory=list)
    http_directives: list[Directive] = field(default_factory=list)
    file: str = ""
    line: int = 0
    index: int = 0

    @property
    def ssl(self) -> bool:
        return any(listen.ssl for listen in self.listens)

    @property
    def ports(self) -> set[int]:
        return {listen.port for listen in self.listens}

    def own(self, name: str) -> list[Directive]:
        return [d for d in self.directives if d.name == name]

    def one(self, name: str, default: str | None = None) -> str | None:
        found = self.own(name)
        if found and found[-1].args:
            return found[-1].args[0]
        return default

    def effective(self, name: str) -> list[Directive]:
        found = self.own(name)
        return found or [d for d in self.http_directives if d.name == name]

    def is_default(self, port: int | None = None) -> bool:
        return any(listen.default_server and (port is None or listen.port == port)
                   for listen in self.listens)

    def iter_locations(self) -> list[Location]:
        out: list[Location] = []

        def walk(items: list[Location]) -> None:
            for loc in items:
                out.append(loc)
                walk(loc.children)

        walk(self.locations)
        return out

    def named_location(self, name: str) -> Location | None:
        wanted = name[1:] if name.startswith("@") else name
        for loc in self.iter_locations():
            if loc.modifier == "@" and loc.pattern.lstrip("@") == wanted:
                return loc
        return None

    @property
    def label(self) -> str:
        return ", ".join(self.names) or "(이름 없음)"


@dataclass
class UpstreamServer:
    address: str
    port: int | None = None
    params: list[str] = field(default_factory=list)
    file: str = ""
    line: int = 0

    @property
    def backup(self) -> bool:
        return "backup" in self.params

    @property
    def down(self) -> bool:
        return "down" in self.params

    @property
    def max_fails(self) -> str | None:
        for param in self.params:
            if param.startswith("max_fails="):
                return param.split("=", 1)[1]
        return None

    @property
    def weight(self) -> str | None:
        for param in self.params:
            if param.startswith("weight="):
                return param.split("=", 1)[1]
        return None


@dataclass
class Upstream:
    name: str
    servers: list[UpstreamServer] = field(default_factory=list)
    directives: list[Directive] = field(default_factory=list)
    file: str = ""
    line: int = 0

    def one(self, name: str, default: str | None = None) -> str | None:
        found = [d for d in self.directives if d.name == name]
        if found and found[-1].args:
            return found[-1].args[0]
        return default

    @property
    def keepalive(self) -> bool:
        return any(d.name == "keepalive" for d in self.directives)


@dataclass
class MapEntry:
    key: str
    value: str


@dataclass
class MapBlock:
    source: str
    target: str
    entries: list[MapEntry] = field(default_factory=list)
    file: str = ""
    line: int = 0


@dataclass
class Model:
    loaded: Loaded
    http_directives: list[Directive] = field(default_factory=list)
    servers: list[Server] = field(default_factory=list)
    upstreams: list[Upstream] = field(default_factory=list)
    maps: list[MapBlock] = field(default_factory=list)
    stream_blocks: int = 0
    warnings: list[str] = field(default_factory=list)

    @property
    def errors(self) -> list[ParseError]:
        return self.loaded.errors

    @property
    def files(self) -> list[ConfigFile]:
        return self.loaded.files

    def all_directives(self) -> list[Directive]:
        return self.loaded.all_directives()

    def find(self, name: str) -> list[Directive]:
        return [d for d in self.all_directives() if d.name == name]

    def upstream(self, name: str) -> Upstream | None:
        for up in self.upstreams:
            if up.name == name:
                return up
        return None

    def map_for(self, target: str) -> MapBlock | None:
        for block in self.maps:
            if block.target == target:
                return block
        return None

    def servers_on(self, port: int) -> list[Server]:
        return [s for s in self.servers if port in s.ports]

    def default_server(self, port: int) -> Server | None:
        for server in self.servers_on(port):
            if server.is_default(port):
                return server
        return None

    def summary(self) -> dict[str, int]:
        locations = sum(len(s.iter_locations()) for s in self.servers)
        return {"files": len(self.files), "servers": len(self.servers), "locations": locations,
                "upstreams": len(self.upstreams), "maps": len(self.maps),
                "includes": len(self.loaded.includes),
                "errors": len(self.loaded.errors)}


def split_upstream_server(args: list[str] | str) -> UpstreamServer:
    """`server 10.0.0.1:8080 weight=2 backup;` → 주소·포트·파라미터."""
    parts = [args] if isinstance(args, str) else list(args)
    if not parts:
        return UpstreamServer("")
    address, rest = parts[0], parts[1:]
    port = None
    match = re.search(r":(\d+)$", address)
    if match and not address.startswith("unix:"):
        port = int(match.group(1))
        address = address[: match.start()]
    return UpstreamServer(address, port, rest)


def _locations(block: list[Directive], server: Server, parent: Location | None = None) -> list[Location]:
    out: list[Location] = []
    for directive in block:
        if directive.name != "location":
            continue
        args = list(directive.args)
        modifier = ""
        if args and args[0] in LOCATION_MODIFIERS:
            modifier = args[0]
            args = args[1:]
        elif args:
            first = args[0]
            for candidate in ("^~", "~*", "~", "=", "@"):
                if first.startswith(candidate) and len(first) > len(candidate):
                    modifier = candidate
                    args = [first[len(candidate):]] + args[1:]
                    break
        pattern = " ".join(args)
        loc = Location(modifier, pattern, list(directive.block or []), [], parent, server,
                       directive.file, directive.line)
        loc.children = _locations(loc.directives, server, loc)
        out.append(loc)
    return out


def _servers(block: list[Directive], http_directives: list[Directive], model: Model) -> list[Server]:
    out: list[Server] = []
    for directive in block:
        if directive.name != "server":
            continue
        body = list(directive.block or [])
        server = Server(body, [], [], [], http_directives, directive.file, directive.line, len(out))
        server.listens = [parse_listen(d) for d in body if d.name == "listen"]
        names: list[str] = []
        for d in body:
            if d.name == "server_name":
                names.extend(d.args)
        server.names = names or [""]
        server.locations = _locations(body, server)
        out.append(server)
    return out


def _upstreams(block: list[Directive]) -> list[Upstream]:
    out: list[Upstream] = []
    for directive in block:
        if directive.name != "upstream" or not directive.args:
            continue
        body = list(directive.block or [])
        servers: list[UpstreamServer] = []
        for d in body:
            if d.name == "server":
                server = split_upstream_server(d.args)
                server.file, server.line = d.file, d.line
                servers.append(server)
        out.append(Upstream(directive.args[0], servers, body, directive.file, directive.line))
    return out


def _maps(block: list[Directive]) -> list[MapBlock]:
    out: list[MapBlock] = []
    for directive in block:
        if directive.name != "map" or len(directive.args) < 2:
            continue
        body = list(directive.block or [])
        entries = [MapEntry(d.name, d.args[-1] if d.args else "")
                   for d in body if d.args]
        out.append(MapBlock(directive.args[0], directive.args[1], entries, directive.file, directive.line))
    return out


def build(loaded: Loaded) -> Model:
    model = Model(loaded)
    http_blocks = [d for d in loaded.directives if d.name == "http"]
    model.stream_blocks = len([d for d in loaded.directives if d.name == "stream"])
    if len(http_blocks) > 1:
        model.warnings.append("`http` 블록이 여러 개입니다 — nginx 는 하나만 허용합니다")
    if len(http_blocks) == 1:
        http = http_blocks[0]
        model.http_directives = list(http.block or [])
        model.servers = _servers(model.http_directives, model.http_directives, model)
        model.upstreams = _upstreams(model.http_directives)
        model.maps = _maps(model.http_directives)
    # `http` 밖의 server 블록 — nginx 는 stream 에서만 허용한다
    for directive in loaded.directives:
        if directive.name == "server" and directive not in [d for d in (http_blocks[0].block if http_blocks else [])]:
            model.warnings.append(f"{directive.where()}: `http` 밖의 server 블록")
    return model


def load_model(path: str | Path, prefix: str | Path | None = None, follow_includes: bool = True) -> Model:
    return build(load(path, prefix=prefix, follow_includes=follow_includes))
