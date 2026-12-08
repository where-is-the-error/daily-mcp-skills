"""사람이 읽는 보고서 — CLI 와 MCP 가 같은 함수를 쓴다."""

from __future__ import annotations

from .audit import Audit, Difference, area_counts
from .model import Location, Model, Server
from .resolver import Resolution, Request, resolve
from .rules import AREAS, RULES, Finding

SEVERITY_MARK = {"block": "■", "warn": "▲", "info": "·"}
SEVERITY_LABEL = {"block": "막음", "warn": "주의", "info": "참고"}


def render_summary(audit: Audit, limit: int = 12) -> str:
    model = audit.model
    stats = model.summary()
    lines = [
        f"nginx-guard — {model.loaded.root}",
        f"파일 {stats['files']} · server {stats['servers']} · location {stats['locations']} "
        f"· upstream {stats['upstreams']} · map {stats['maps']} · include {stats['includes']}",
        "",
        f"점수 {audit.score}/100 · 판정 {audit.verdict} · 규칙 {len(RULES)}종 확인",
        f"막음 {audit.counts['block']} · 주의 {audit.counts['warn']} · 참고 {audit.counts['info']}",
    ]
    if model.errors:
        lines.append(f"읽지 못한 줄 {len(model.errors)}개 — 아래 문법 항목을 먼저 고치세요")
    if audit.findings:
        lines.append("")
        current_area = None
        shown = 0
        total = len(audit.findings)
        for finding in audit.findings:
            if limit > 0 and shown >= limit:
                lines.append(f"... 외 {total - shown}건 (전체는 --limit 0)")
                break
            if finding.area != current_area:
                current_area = finding.area
                lines.append(f"■ {current_area}")
            lines.append(f"  {SEVERITY_MARK[finding.severity]} {finding.rule}  {finding.where}")
            if finding.evidence:
                lines.append(f"     {finding.evidence}")
            lines.append(f"     → {finding.fix}")
            shown += 1
    else:
        lines.append("\n막는 것도, 주의도 없습니다.")
    return "\n".join(lines)


def render_servers(model: Model) -> str:
    if not model.servers:
        return "server 블록이 없습니다."
    lines = []
    for index, server in enumerate(model.servers):
        listens = ", ".join(listen.label + (" ssl" if listen.ssl else "")
                            + (" default_server" if listen.default_server else "")
                            for listen in server.listens) or "(listen 없음 → 80)"
        flags = []
        if server.ssl:
            flags.append("TLS")
        lines.append(f"[{index}] {', '.join(server.names) or '(이름 없음)'}  —  {listens}"
                     + (f"  · {', '.join(flags)}" if flags else ""))
        lines.append(f"     {server.file}:{server.line} · location {len(server.iter_locations())}")
        for loc in server.locations:
            _render_location(lines, loc, 2)
    return "\n".join(lines)


def _render_location(lines: list[str], loc: Location, depth: int) -> None:
    kind = {"exact": "= 정확", "prefix": "prefix", "prefix-noregex": "^~ 정규식 금지",
            "regex": "~ 정규식", "regex-ci": "~* 정규식(대소문자 무시)", "named": "@named"}[loc.kind]
    handler = ""
    for name in ("return", "proxy_pass", "fastcgi_pass", "try_files", "root", "alias"):
        found = loc.own(name)
        if found:
            handler = " · " + found[0].text()[:60]
            break
    lines.append("  " * depth + f"{loc.short}   [{kind}]{handler}   ({loc.line})")
    for child in loc.children:
        _render_location(lines, child, depth + 1)


def _server_by_ref(model: Model, ref: str) -> Server:
    servers = model.servers
    if not servers:
        raise ValueError("server 가 없습니다")
    if ref in ("", "0"):
        return servers[0]
    if ref.isdigit():
        index = int(ref)
        if index < len(servers):
            return servers[index]
        raise ValueError(f"server 번호 {index} 가 없습니다 (0~{len(servers) - 1})")
    for server in servers:
        if ref in server.names or ref == ", ".join(server.names):
            return server
    raise ValueError(f"`{ref}` 이름의 server 가 없습니다")


def render_resolution(resolution: Resolution, model: Model | None = None) -> str:
    request = resolution.request
    lines = [f"요청 {request.method} {request.uri}  Host: {request.host or '(없음)'}  "
             f"→ {request.scheme}://…:{request.port}"]
    if resolution.server is not None:
        lines.append(f"server  {', '.join(resolution.server.names) or '(이름 없음)'}  "
                     f"({resolution.server.file}:{resolution.server.line})")
    chosen_name = next((c for c in resolution.server_trace if c.matched), None)
    if chosen_name:
        lines.append(f"  server 선택: {chosen_name.label} — {chosen_name.reason}")
    if resolution.location_trace:
        chosen = resolution.location.short if resolution.location else "(없음)"
        route = [c.label for c in resolution.location_trace if c.matched]
        lines.append(f"  location 선택: {chosen}" + (f"   (후보 {' → '.join(route)})" if len(route) > 1 else ""))
    lines.append("")
    if resolution.error:
        lines.append(f"결과  설정 오류 — {resolution.error}")
    else:
        lines.append(f"location  {resolution.location.short if resolution.location else '(없음)'}")
        lines.append(f"처리      {resolution.handler}"
                     + (f" {resolution.status}" if resolution.status else ""))
        if resolution.target:
            lines.append(f"대상      {resolution.target}")
        if resolution.upstream is not None:
            lines.append(f"upstream  {resolution.upstream.name} "
                         f"({len(resolution.upstream.servers)}대)")
        if resolution.uri != request.uri:
            lines.append(f"넘기는 URI  {resolution.uri}")
        if resolution.chain:
            lines.append(f"문맥      {' ⊂ '.join(resolution.chain)}")
    if resolution.rewrites:
        lines.append("\nrewrite")
        lines.extend("  " + line for line in resolution.rewrites)
    if resolution.headers:
        lines.append("\n응답 헤더 (add_header 상속 적용)")
        for name, value, source, always in resolution.headers:
            lines.append(f"  {name}: {value}" + ("  [always]" if always else "") + f"   ← {source}")
    if resolution.notes:
        lines.append("\n계산하지 못한 것 / 메모")
        lines.extend("  · " + note for note in resolution.notes)
    return "\n".join(lines)


def render_headers(model: Model, request: Request) -> str:
    resolution = resolve(model, request)
    if resolution.location is None:
        return render_resolution(resolution, model)
    location = resolution.location
    lines = [f"{request.uri} → {location.short}", ""]
    own = location.own("add_header")
    inherited = [(name, value, source, always) for name, value, source, always in resolution.headers]
    lines.append(f"이 location 의 add_header: {len(own)}개")
    for directive in own:
        lines.append(f"  {directive.text()}   ({directive.line})")
    if not own:
        lines.append("  (없음 — 부모 것을 물려받습니다)")
    else:
        dropped_levels = []
        for level in list(location.chain())[:-1]:
            if level.own("add_header"):
                dropped_levels.append(level.label)
        if location.parent is None and resolution.server and resolution.server.effective("add_header"):
            dropped_levels.append("server/http")
        elif location.parent is not None and location.parent.effective("add_header"):
            dropped_levels.append(location.parent.label)
        if dropped_levels:
            lines.append("  ⚠ 자식에 add_header 가 있어 부모의 헤더는 전부 상속되지 않습니다: "
                         + ", ".join(dropped_levels))
    lines.append("")
    lines.append("실제로 나가는 add_header")
    if not inherited:
        lines.append("  (없음)")
    for name, value, source, always in inherited:
        lines.append(f"  {name}: {value}" + ("  [always]" if always else "") + f"   ← {source}")
    proxy = resolution.proxy_headers
    if proxy:
        lines.append("")
        lines.append("proxy_set_header")
        for name, value, source in proxy:
            lines.append(f"  {name}: {value}   ← {source}")
    return "\n".join(lines)


def render_upstreams(model: Model) -> str:
    if not model.upstreams:
        return "upstream 블록이 없습니다 — proxy_pass 가 주소를 직접 가리킵니다."
    lines = []
    for up in model.upstreams:
        method = "keepalive" if up.keepalive else "기본(round-robin)"
        lines.append(f"{up.name}   server {len(up.servers)}대 · {method}   ({up.file}:{up.line})")
        for server in up.servers:
            flags = []
            if server.backup:
                flags.append("backup")
            if server.down:
                flags.append("down")
            if server.weight:
                flags.append(f"weight={server.weight}")
            if server.max_fails is not None:
                flags.append(f"max_fails={server.max_fails}")
            port = f":{server.port}" if server.port else ""
            lines.append(f"  {server.address}{port}" + (f"  [{', '.join(flags)}]" if flags else ""))
        for directive in up.directives:
            if directive.name not in ("server",):
                lines.append(f"  {directive.text()}")
    return "\n".join(lines)


def render_tls(model: Model) -> str:
    protocols = [d.text() for d in model.find("ssl_protocols")]
    ciphers = [d.text() for d in model.find("ssl_ciphers")]
    lines = ["TLS"]
    lines.append("  ssl_protocols  " + (", ".join(protocols) if protocols else "(기본값: TLSv1.2 TLSv1.3)"))
    if ciphers:
        lines.append("  ssl_ciphers    " + " ".join(ciphers)[:120])
    ssl_servers = [s for s in model.servers if s.ssl]
    if not ssl_servers:
        lines.append("  ssl listener 없음")
    for server in ssl_servers:
        lines.append(f"  {', '.join(server.names)}  —  {', '.join(l.label for l in server.listens if l.ssl)}")
        for name in ("ssl_certificate", "ssl_certificate_key", "ssl_session_cache", "ssl_stapling"):
            values = server.effective(name)
            lines.append(f"    {name}: {values[-1].args[0] if values else '(없음)'}")
        hsts = [d for d in server.effective("add_header")
                if d.args and d.args[0].lower() == "strict-transport-security"]
        lines.append(f"    HSTS: {hsts[-1].args[1] if hsts else '(없음)'}")
    return "\n".join(lines)


def render_rules(area: str = "") -> str:
    lines = []
    for area_name in AREAS:
        rules = [rule for rule in RULES.values() if rule.area == area_name]
        if area and area != area_name:
            continue
        lines.append(f"■ {area_name} ({len(rules)})")
        for rule in rules:
            lines.append(f"  {rule.id:<34} {SEVERITY_LABEL[rule.severity]:<3} {rule.title}")
    lines.append("")
    lines.append(f"합계 {len(RULES)}종")
    return "\n".join(lines)


def render_explain(rule_id: str) -> str:
    rule = RULES.get(rule_id)
    if rule is None:
        close = [rid for rid in RULES if rule_id in rid][:5]
        return f"`{rule_id}` 규칙이 없습니다." + (f" 비슷한 것: {', '.join(close)}" if close else "")
    return "\n".join([
        f"[{rule.area}] {rule.id}  ({SEVERITY_LABEL[rule.severity]})",
        rule.title, "",
        f"왜: {rule.why}",
        f"고치기: {rule.fix}",
        f"근거: {rule.ref}" if rule.ref else "",
    ]).strip()


def render_compare(diff: Difference) -> str:
    lines = [
        "고치기 전 → 후",
        f"  점수  {diff.before.score} → {diff.after.score}",
        f"  판정  {diff.before.verdict} → {diff.after.verdict}",
        f"  막음  {diff.before.counts['block']} → {diff.after.counts['block']}",
        f"  주의  {diff.before.counts['warn']} → {diff.after.counts['warn']}",
        f"  참고  {diff.before.counts['info']} → {diff.after.counts['info']}",
    ]
    if diff.fixed:
        lines.append("\n해결된 규칙")
        for rule_id in diff.fixed:
            rule = RULES.get(rule_id)
            lines.append(f"  ✓ [{rule_id}] {rule.title if rule else ''}")
    if diff.added:
        lines.append("\n새로 생긴 규칙")
        for rule_id in diff.added:
            rule = RULES.get(rule_id)
            lines.append(f"  + [{rule_id}] {rule.title if rule else ''}")
    return "\n".join(lines)


def render_overview(model: Model, audit: Audit) -> str:
    lines = [render_summary(audit, limit=0).split("\n\n")[0]]
    lines.append("")
    lines.append("영역별")
    for area, count in area_counts(audit):
        lines.append(f"  {area:<8} {count}")
    by_rule = audit.by_rule()
    if by_rule:
        top = sorted(by_rule.items(), key=lambda item: -len(item[1]))[:8]
        lines.append("")
        lines.append("많이 걸린 규칙")
        for rule_id, findings in top:
            lines.append(f"  {rule_id:<34} {len(findings)}곳")
    return "\n".join(lines)


def finding_line(finding: Finding) -> str:
    return (f"{SEVERITY_MARK[finding.severity]} [{finding.severity}] {finding.rule} "
            f"{finding.where} — {finding.evidence or finding.title}")
