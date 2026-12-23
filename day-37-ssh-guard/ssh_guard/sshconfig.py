"""ssh_config(~/.ssh/config) 를 ssh(1) 처럼 읽는다 — Host·Match·첫 값이 이긴다.

* `Host` 뒤의 줄은 별칭이 그 패턴들(글롭·`!` 부정)에 맞을 때만 적용된다.
* 첫 값이 이기고, **IdentityFile · CertificateFile · LocalForward · RemoteForward ·
  SendEnv** 만 목록으로 쌓인다.
* `Include` 는 상대 경로를 여기서는 **포함한 파일의 폴더** 기준으로 푼다 (OpenSSH 는 ~/.ssh 기준,
  README 한계 참고).
* `%h %n %p %r %u %d %%` 토큰을 편다.
"""

from __future__ import annotations

import fnmatch
import glob
import re
from dataclasses import dataclass, field
from pathlib import Path

from .sshd import ParseIssue, pattern_list_match

CLIENT_DEFAULTS: dict[str, list[str]] = {
    "hostname": [],
    "user": [],
    "port": ["22"],
    "stricthostkeychecking": ["ask"],
    "userknownhostsfile": ["~/.ssh/known_hosts", "~/.ssh/known_hosts2"],
    "globalknownhostsfile": ["/etc/ssh/ssh_known_hosts", "/etc/ssh/ssh_known_hosts2"],
    "hashknownhosts": ["no"],
    "forwardagent": ["no"],
    "forwardx11": ["no"],
    "forwardx11trusted": ["no"],
    "identitiesonly": ["no"],
    "serveraliveinterval": ["0"],
    "serveralivecountmax": ["3"],
    "connecttimeout": ["0"],
    "controlmaster": ["no"],
    "controlpersist": ["no"],
    "controlpath": ["none"],
    "identityfile": [],
    "certificatefile": [],
    "pubkeyauthentication": ["yes"],
    "passwordauthentication": ["yes"],
    "kbdinteractiveauthentication": ["yes"],
    "hostbasedauthentication": ["no"],
    "proxycommand": ["none"],
    "proxyjump": ["none"],
    "checkhostip": ["no"],
    "addkeystoagent": ["no"],
    "compression": ["yes"],
    "loglevel": ["INFO"],
    "batchmode": ["no"],
    "sendenv": [],
    "localforward": [],
    "remoteforward": [],
    "dynamicforward": [],
    "remotecommand": ["none"],
    "requesttty": ["auto"],
    "permitlocalcommand": ["no"],
    "localcommand": ["none"],
    "knownhostscommand": ["none"],
    "ignoreunknown": [],
    "hostkeyalias": [],
    "canonicalizehostname": ["no"],
    "kexalgorithms": [
        "sntrup761x25519-sha512@openssh.com", "curve25519-sha256", "curve25519-sha256@libssh.org",
        "ecdh-sha2-nistp256", "ecdh-sha2-nistp384", "ecdh-sha2-nistp521",
        "diffie-hellman-group-exchange-sha256", "diffie-hellman-group16-sha512",
        "diffie-hellman-group18-sha512", "diffie-hellman-group14-sha256",
    ],
    "ciphers": [
        "chacha20-poly1305@openssh.com", "aes128-ctr", "aes192-ctr", "aes256-ctr",
        "aes128-gcm@openssh.com", "aes256-gcm@openssh.com",
    ],
    "macs": [
        "umac-64-etm@openssh.com", "umac-128-etm@openssh.com", "hmac-sha2-256-etm@openssh.com",
        "hmac-sha2-512-etm@openssh.com", "hmac-sha1-etm@openssh.com", "umac-64@openssh.com",
        "umac-128@openssh.com", "hmac-sha2-256", "hmac-sha2-512", "hmac-sha1",
    ],
    "hostkeyalgorithms": [
        "ssh-ed25519-cert-v01@openssh.com", "ecdsa-sha2-nistp256-cert-v01@openssh.com",
        "ecdsa-sha2-nistp384-cert-v01@openssh.com", "ecdsa-sha2-nistp521-cert-v01@openssh.com",
        "sk-ssh-ed25519-cert-v01@openssh.com", "sk-ecdsa-sha2-nistp256-cert-v01@openssh.com",
        "rsa-sha2-512-cert-v01@openssh.com", "rsa-sha2-256-cert-v01@openssh.com",
        "ssh-ed25519", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521",
        "sk-ssh-ed25519@openssh.com", "sk-ecdsa-sha2-nistp256@openssh.com",
        "rsa-sha2-512", "rsa-sha2-256",
    ],
    "pubkeyacceptedalgorithms": [
        "ssh-ed25519-cert-v01@openssh.com", "ecdsa-sha2-nistp256-cert-v01@openssh.com",
        "ecdsa-sha2-nistp384-cert-v01@openssh.com", "ecdsa-sha2-nistp521-cert-v01@openssh.com",
        "sk-ssh-ed25519-cert-v01@openssh.com", "sk-ecdsa-sha2-nistp256-cert-v01@openssh.com",
        "rsa-sha2-512-cert-v01@openssh.com", "rsa-sha2-256-cert-v01@openssh.com",
        "ssh-ed25519", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521",
        "sk-ssh-ed25519@openssh.com", "sk-ecdsa-sha2-nistp256@openssh.com",
        "rsa-sha2-512", "rsa-sha2-256",
    ],
    "casignaturealgorithms": [
        "ssh-ed25519", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521",
        "sk-ssh-ed25519@openssh.com", "sk-ecdsa-sha2-nistp256@openssh.com",
        "rsa-sha2-512", "rsa-sha2-256",
    ],
}

CLIENT_ACCUMULATE = {
    "identityfile", "certificatefile", "localforward", "remoteforward", "sendenv", "setenv",
    "dynamicforward",
}

KNOWN_CLIENT_KEYWORDS = {
    "addkeystoagent", "addressfamily", "batchmode", "bindaddress", "bindinterface",
    "canonicaldomains", "canonicalizefallbacklocal", "canonicalizehostname",
    "canonicalizemaxdots", "canonicalizepermittedcnames", "casignaturealgorithms",
    "certificatefile", "channeltimeout", "checkhostip", "ciphers", "clearallforwardings",
    "compression", "connectionattempts", "connecttimeout", "controlmaster", "controlpath",
    "controlpersist", "dynamicforward", "enableescapecommandline", "escapechar",
    "forkafterauthentication", "forwardagent", "forwardx11", "forwardx11timeout",
    "forwardx11trusted", "gatewayports", "globalknownhostsfile", "gssapiauthentication",
    "gssapidelegatecredentials", "hashknownhosts", "host", "hostbasedacceptedalgorithms",
    "hostbasedauthentication", "hostkeyalgorithms", "hostkeyalias", "hostname",
    "identitiesonly", "identityagent", "identityfile", "ignoreunknown", "include", "ipqos",
    "kbdinteractiveauthentication", "kbdinteractivedevices", "kexalgorithms",
    "knownhostscommand", "localcommand", "localforward", "loglevel", "logverbose", "macs",
    "match", "nohostauthenticationforlocalhost", "numberofpasswordprompts",
    "passwordauthentication", "permitlocalcommand", "permitremoteopen", "pkcs11provider",
    "port", "preferredauthentications", "proxycommand", "proxyjump", "proxyusefdpass",
    "pubkeyacceptedalgorithms", "pubkeyauthentication", "rekeylimit", "remotecommand",
    "remoteforward", "requesttty", "requiredrsasize", "revokedhostkeys",
    "securitykeyprovider", "sendenv", "serveralivecountmax", "serveraliveinterval",
    "sessiontype", "setenv", "stdinNull".lower(), "streamlocalbindmask",
    "streamlocalbindunlink", "stricthostkeychecking", "syslogfacility", "tag", "tcpkeepalive",
    "tunnel", "tunneldevice", "updatehostkeys", "user", "userknownhostsfile",
    "verifyhostkeydns", "visualhostkey", "xauthlocation",
}

CLIENT_MATCH_LABELS = {"host", "originalhost", "user", "localuser", "exec", "canonical", "final", "tagged", "all"}


@dataclass
class HostBlock:
    patterns: list[str]
    file: str
    line: int

    def label(self) -> str:
        return " ".join(self.patterns)

    def matches(self, alias: str) -> bool:
        positives = [p for p in self.patterns if not p.startswith("!")]
        negatives = [p[1:] for p in self.patterns if p.startswith("!")]
        if any(fnmatch.fnmatchcase(alias, n) for n in negatives):
            return False
        if not positives:
            return True
        return any(fnmatch.fnmatchcase(alias, p) for p in positives)


@dataclass
class ClientMatch:
    criteria: list[tuple[str, str]]
    all_: bool
    file: str
    line: int

    def label(self) -> str:
        if self.all_:
            return "all"
        return " ".join(f"{k} {v}" for k, v in self.criteria)


@dataclass
class ClientEntry:
    keyword: str
    original: str
    value: str
    file: str
    line: int
    host: HostBlock | None = None
    match: ClientMatch | None = None


@dataclass
class ClientDoc:
    name: str
    path: str | None
    entries: list[ClientEntry] = field(default_factory=list)
    host_blocks: list[HostBlock] = field(default_factory=list)
    match_blocks: list[ClientMatch] = field(default_factory=list)
    issues: list[ParseIssue] = field(default_factory=list)
    include_files: list[str] = field(default_factory=list)
    empty: bool = False
    lines: int = 0
    text: str = ""

    def add_issue(self, code: str, message: str, file: str, line: int) -> None:
        self.issues.append(ParseIssue(code, message, file, line))


def _split_keyword(text: str) -> tuple[str, str] | None:
    match = re.match(r"^([A-Za-z][A-Za-z0-9]*)(?:\s*=\s*|\s+)(.+)$", text)
    if match:
        return match.group(1), match.group(2).strip()
    return None


def _unquote(value: str, doc: ClientDoc, file: str, line: int) -> str:
    if value.startswith('"'):
        end = value.find('"', 1)
        if end == -1:
            doc.add_issue("parse-unterminated-quote", "닫히지 않은 따옴표", file, line)
            return value[1:]
        return value[1:end] + value[end + 1:].strip()
    if value.count('"') % 2 == 1:
        doc.add_issue("parse-unterminated-quote", "닫히지 않은 따옴표", file, line)
        return value.replace('"', "")
    return value


def _parse_client_match(tokens_text: str, doc: ClientDoc, file: str, line: int) -> ClientMatch:
    tokens = tokens_text.split()
    if len(tokens) == 1 and tokens[0].lower() == "all":
        return ClientMatch([], True, file, line)
    criteria: list[tuple[str, str]] = []
    index = 0
    bad = False
    while index < len(tokens):
        token = tokens[index]
        if "=" in token and token.split("=", 1)[0].lower() in CLIENT_MATCH_LABELS:
            label, value = token.split("=", 1)
            index += 1
        else:
            label = token
            if index + 1 >= len(tokens):
                bad = True
                break
            value = tokens[index + 1]
            index += 2
        label = label.lower()
        if label == "all" or label not in CLIENT_MATCH_LABELS:
            bad = True
            continue
        criteria.append((label, value))
    if bad:
        doc.add_issue("parse-unknown-match-criteria", f"알 수 없는 Match 조건: {tokens_text.strip()}", file, line)
    return ClientMatch(criteria, False, file, line)


def parse_client_text(text: str, name: str = "<ssh_config>", path: str | None = None,
                      base_dir: Path | None = None, *, _doc: ClientDoc | None = None,
                      _depth: int = 0, _host: HostBlock | None = None,
                      _match: ClientMatch | None = None) -> ClientDoc:
    doc = _doc if _doc is not None else ClientDoc(name=name, path=path)
    if _depth > 16:
        doc.add_issue("parse-include-missing", "Include 깊이 한도(16)를 넘었다", name, 0)
        return doc
    if base_dir is None and path:
        base_dir = Path(path).resolve().parent
    lines = text.splitlines()
    if _doc is None:
        doc.lines = len(lines)
        doc.text = text
        if not [ln for ln in lines if ln.strip() and not ln.lstrip().startswith("#")]:
            doc.empty = True
    host: HostBlock | None = _host
    match: ClientMatch | None = _match
    for number, raw_line in enumerate(lines, start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parsed = _split_keyword(stripped)
        if parsed is None:
            doc.add_issue("parse-malformed-line", f"지시어에 값이 없다: {stripped[:60]}", name, number)
            continue
        original, rest = parsed
        keyword = original.lower()
        if keyword == "host":
            patterns = rest.split()
            host = HostBlock(patterns, name, number)
            match = None
            doc.host_blocks.append(host)
            continue
        if keyword == "match":
            match = _parse_client_match(rest, doc, name, number)
            if match.all_:
                match = None
            else:
                doc.match_blocks.append(match)
            continue
        if keyword == "include":
            patterns = rest.split()
            if not patterns:
                doc.add_issue("parse-malformed-line", "Include 에 경로가 없다", name, number)
                continue
            for pattern in patterns:
                pattern = _unquote(pattern, doc, name, number)
                candidate = Path(pattern)
                if candidate.is_absolute():
                    matches = sorted(glob.glob(pattern))
                elif base_dir is not None:
                    matches = sorted(glob.glob(str(base_dir / pattern)))
                else:
                    matches = []
                if not matches:
                    doc.add_issue("parse-include-missing", f"Include 대상을 찾지 못함: {pattern}", name, number)
                    continue
                for found in matches:
                    target = Path(found)
                    if not target.is_file():
                        continue
                    try:
                        included = target.read_text(encoding="utf-8", errors="replace")
                    except OSError:
                        doc.add_issue("parse-include-missing", f"Include 파일을 읽지 못함: {found}", name, number)
                        continue
                    doc.include_files.append(str(target))
                    parse_client_text(included, name=str(target), path=str(target),
                                      base_dir=target.resolve().parent, _doc=doc, _depth=_depth + 1,
                                      _host=host, _match=match)
            continue
        if keyword not in KNOWN_CLIENT_KEYWORDS:
            doc.add_issue("parse-unknown-client-keyword", f"ssh_config 에 없는 지시어: {original}", name, number)
            continue
        value = _unquote(rest, doc, name, number)
        if keyword == "port":
            try:
                port = int(value)
                if not 1 <= port <= 65535:
                    raise ValueError
            except ValueError:
                doc.add_issue("parse-invalid-port", f"Port 값이 이상하다: {value}", name, number)
        doc.entries.append(ClientEntry(keyword, original, value, name, number, host, match))
    return doc


def parse_client_file(path: str | Path) -> ClientDoc:
    p = Path(path)
    return parse_client_text(p.read_text(encoding="utf-8", errors="replace"), name=p.name, path=str(p))


def evaluate_client_match(match: ClientMatch, alias: str, ctx: dict | None) -> str:
    ctx = ctx or {}
    if match.all_:
        return "yes"
    for label, pattern in match.criteria:
        if label in ("host", "originalhost"):
            if not pattern_list_match(alias, pattern, case=False):
                return "no"
        elif label == "user":
            remote_user = ctx.get("user")
            if not remote_user:
                return "unknown"
            if not pattern_list_match(str(remote_user), pattern, case=True):
                return "no"
        elif label == "localuser":
            local_user = ctx.get("local_user")
            if not local_user:
                return "unknown"
            if not pattern_list_match(str(local_user), pattern, case=True):
                return "no"
        else:  # exec · canonical · final · tagged
            return "unknown"
    return "yes"


@dataclass
class ClientEffectiveValue:
    keyword: str
    values: list[str]
    file: str | None
    line: int | None
    default: bool

    @property
    def text(self) -> str:
        return " ".join(self.values)

    @property
    def source(self) -> str:
        if self.default or not self.file:
            return "기본값"
        return f"{self.file}:{self.line}"


@dataclass
class ClientEffective:
    alias: str
    values: dict[str, ClientEffectiveValue]
    alias_found: bool
    unevaluated: list[ClientMatch]
    duplicates: list[tuple[ClientEntry, ClientEntry]]
    star_first: bool

    def text(self, key: str) -> str:
        return self.values[key].text

    def __getitem__(self, key: str) -> ClientEffectiveValue:
        return self.values[key]

    def list(self, key: str) -> list[str]:
        return list(self.values[key].values)

    def boolean(self, key: str) -> bool:
        return self.text(key).strip().lower() in ("yes", "true", "on", "1")


def expand_tokens(value: str, alias: str, effective: dict[str, ClientEffectiveValue],
                  ctx: dict | None = None) -> str:
    ctx = ctx or {}
    port = effective["port"].text if "port" in effective else "22"
    user = effective["user"].text if "user" in effective and effective["user"].values else (ctx.get("user") or "")
    local_user = ctx.get("local_user") or ""
    home = ctx.get("home") or str(Path.home())
    out = value
    out = out.replace("%%", "\0")
    out = out.replace("%h", alias).replace("%n", alias)
    out = out.replace("%p", port).replace("%r", user).replace("%u", local_user).replace("%d", home)
    out = out.replace("\0", "%")
    if out.startswith("~/"):
        out = str(Path(home) / out[2:])
    elif out == "~":
        out = home
    return out


def effective_client(doc: ClientDoc, alias: str, ctx: dict | None = None) -> ClientEffective:
    ctx = ctx or {}
    values: dict[str, ClientEffectiveValue] = {}
    seen_nonaccum: dict[str, ClientEntry] = {}
    duplicates: list[tuple[ClientEntry, ClientEntry]] = []
    unevaluated: list[ClientMatch] = []
    unknown_seen: set[tuple[str, int]] = set()
    alias_found = False

    for entry in doc.entries:
        if entry.host is not None:
            if not entry.host.matches(alias):
                continue
            if not entry.host.patterns or entry.host.patterns == ["*"]:
                pass
            else:
                alias_found = True
        if entry.match is not None:
            verdict = evaluate_client_match(entry.match, alias, ctx)
            if verdict == "unknown":
                key = (entry.match.file, entry.match.line)
                if key not in unknown_seen:
                    unknown_seen.add(key)
                    unevaluated.append(entry.match)
                continue
            if verdict == "no":
                continue
        key = entry.keyword
        if key in CLIENT_ACCUMULATE:
            if key not in values:
                values[key] = ClientEffectiveValue(key, [entry.value], entry.file, entry.line, False)
            else:
                values[key].values.append(entry.value)
            continue
        if key in seen_nonaccum:
            duplicates.append((seen_nonaccum[key], entry))
            continue
        seen_nonaccum[key] = entry
        values[key] = ClientEffectiveValue(key, [entry.value], entry.file, entry.line, False)

    # Host * 가 첫 Host 블록이면 뒤의 설정을 덮는다
    star_first = bool(doc.host_blocks) and doc.host_blocks[0].patterns == ["*"]

    for key, defaults in CLIENT_DEFAULTS.items():
        if key not in values:
            values[key] = ClientEffectiveValue(key, list(defaults), None, None, True)
    if "hostname" in values and values["hostname"].default:
        values["hostname"] = ClientEffectiveValue("hostname", [alias], None, None, True)
    return ClientEffective(alias, values, alias_found, unevaluated, duplicates, star_first)
