"""sshd_config 를 sshd(8) 처럼 읽는다 — Include·Match·첫 값이 이긴다.

OpenSSH 의 sshd_config 는 설정 파일이 아니라 **규칙서**다.

* `Keyword value` 와 `Keyword=value` 둘 다 되고 키워드는 대소문자를 가리지 않는다.
* 같은 키워드가 여러 번 나오면 **처음 얻은 값**이 이긴다 (Accumulate 목록은 예외).
* `Include` 는 그 자리에 파일을 끼워 넣는다.
* `Match` 뒤의 줄들은 조건이 맞는 접속에만 적용되고, `Match all` 이 조건부 블록을 끝낸다.

`sshd -T` 처럼 **기본값까지 채운 유효 설정**을 만들고, 각 값이 어느 파일 몇 번째 줄에서
왔는지 남긴다. 상대 경로 Include 는 OpenSSH 라면 /etc/ssh 기준이지만, 여기서는
오프라인 번들을 재려고 **포함한 파일의 폴더** 기준으로 푼다 (README 한계 참고).
"""

from __future__ import annotations

import fnmatch
import glob
import ipaddress
import re
from dataclasses import dataclass, field
from pathlib import Path

# ------------------------------------------------------------------ 기본값 (OpenSSH 9.6)
DEFAULTS: dict[str, list[str]] = {
    "acceptenv": [],
    "addressfamily": ["any"],
    "allowagentforwarding": ["yes"],
    "allowgroups": [],
    "allowstreamlocalforwarding": ["yes"],
    "allowtcpforwarding": ["yes"],
    "allowusers": [],
    "authenticationmethods": ["any"],
    "authorizedkeysfile": [".ssh/authorized_keys", ".ssh/authorized_keys2"],
    "banner": ["none"],
    "casignaturealgorithms": [
        "ssh-ed25519", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521",
        "sk-ssh-ed25519@openssh.com", "sk-ecdsa-sha2-nistp256@openssh.com",
        "rsa-sha2-512", "rsa-sha2-256",
    ],
    "channeltimeout": ["none"],
    "ciphers": [
        "chacha20-poly1305@openssh.com", "aes128-ctr", "aes192-ctr", "aes256-ctr",
        "aes128-gcm@openssh.com", "aes256-gcm@openssh.com",
    ],
    "clientalivecountmax": ["3"],
    "clientaliveinterval": ["0"],
    "compression": ["yes"],
    "denygroups": [],
    "denyusers": [],
    "disableforwarding": ["no"],
    "gatewayports": ["no"],
    "gssapiauthentication": ["no"],
    "hostbasedacceptedalgorithms": [
        "ssh-ed25519-cert-v01@openssh.com", "ecdsa-sha2-nistp256-cert-v01@openssh.com",
        "ecdsa-sha2-nistp384-cert-v01@openssh.com", "ecdsa-sha2-nistp521-cert-v01@openssh.com",
        "sk-ssh-ed25519-cert-v01@openssh.com", "sk-ecdsa-sha2-nistp256-cert-v01@openssh.com",
        "rsa-sha2-512-cert-v01@openssh.com", "rsa-sha2-256-cert-v01@openssh.com",
        "ssh-ed25519", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521",
        "sk-ssh-ed25519@openssh.com", "sk-ecdsa-sha2-nistp256@openssh.com",
        "rsa-sha2-512", "rsa-sha2-256",
    ],
    "hostbasedauthentication": ["no"],
    "hostcertificate": [],
    "hostkey": [
        "/etc/ssh/ssh_host_rsa_key", "/etc/ssh/ssh_host_ecdsa_key",
        "/etc/ssh/ssh_host_ed25519_key",
    ],
    "hostkeyalgorithms": [
        "ssh-ed25519-cert-v01@openssh.com", "ecdsa-sha2-nistp256-cert-v01@openssh.com",
        "ecdsa-sha2-nistp384-cert-v01@openssh.com", "ecdsa-sha2-nistp521-cert-v01@openssh.com",
        "sk-ssh-ed25519-cert-v01@openssh.com", "sk-ecdsa-sha2-nistp256-cert-v01@openssh.com",
        "rsa-sha2-512-cert-v01@openssh.com", "rsa-sha2-256-cert-v01@openssh.com",
        "ssh-ed25519-cert-v01@openssh.com", "ssh-ed25519", "ecdsa-sha2-nistp256",
        "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521", "sk-ssh-ed25519@openssh.com",
        "sk-ecdsa-sha2-nistp256@openssh.com", "rsa-sha2-512", "rsa-sha2-256",
    ],
    "ignorerhosts": ["yes"],
    "ignoreuserknownhosts": ["no"],
    "kbdinteractiveauthentication": ["yes"],
    "kerberosauthentication": ["no"],
    "kexalgorithms": [
        "sntrup761x25519-sha512@openssh.com", "curve25519-sha256",
        "curve25519-sha256@libssh.org", "ecdh-sha2-nistp256", "ecdh-sha2-nistp384",
        "ecdh-sha2-nistp521", "diffie-hellman-group-exchange-sha256",
        "diffie-hellman-group16-sha512", "diffie-hellman-group18-sha512",
        "diffie-hellman-group14-sha256",
    ],
    "listenaddress": ["0.0.0.0", "::"],
    "logingracetime": ["120"],
    "loglevel": ["INFO"],
    "macs": [
        "umac-64-etm@openssh.com", "umac-128-etm@openssh.com", "hmac-sha2-256-etm@openssh.com",
        "hmac-sha2-512-etm@openssh.com", "hmac-sha1-etm@openssh.com", "umac-64@openssh.com",
        "umac-128@openssh.com", "hmac-sha2-256", "hmac-sha2-512", "hmac-sha1",
    ],
    "maxauthtries": ["6"],
    "maxsessions": ["10"],
    "maxstartups": ["10:30:100"],
    "passwordauthentication": ["yes"],
    "permitemptypasswords": ["no"],
    "permitlisten": ["any"],
    "permitopen": ["any"],
    "permitrootlogin": ["prohibit-password"],
    "permittty": ["yes"],
    "permittunnel": ["no"],
    "permituserenvironment": ["no"],
    "permituserrc": ["yes"],
    "port": ["22"],
    "printmotd": ["yes"],
    "pubkeyacceptedalgorithms": [
        "ssh-ed25519-cert-v01@openssh.com", "ecdsa-sha2-nistp256-cert-v01@openssh.com",
        "ecdsa-sha2-nistp384-cert-v01@openssh.com", "ecdsa-sha2-nistp521-cert-v01@openssh.com",
        "sk-ssh-ed25519-cert-v01@openssh.com", "sk-ecdsa-sha2-nistp256-cert-v01@openssh.com",
        "rsa-sha2-512-cert-v01@openssh.com", "rsa-sha2-256-cert-v01@openssh.com",
        "ssh-ed25519", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521",
        "sk-ssh-ed25519@openssh.com", "sk-ecdsa-sha2-nistp256@openssh.com",
        "rsa-sha2-512", "rsa-sha2-256",
    ],
    "pubkeyauthentication": ["yes"],
    "rekeylimit": ["0", "0"],
    "requiredrsasize": ["1024"],
    "strictmodes": ["yes"],
    "subsystem": [],
    "syslogfacility": ["AUTH"],
    "tcpkeepalive": ["yes"],
    "usedns": ["no"],
    "usepam": ["no"],
    "versionaddendum": ["none"],
    "x11displayoffset": ["10"],
    "x11forwarding": ["no"],
    "x11uselocalhost": ["no"],
}

# 목록으로 쌓이는 키워드 — 첫 값이 아니라 모두 모은다.
ACCUMULATE = {
    "port", "listenaddress", "hostkey", "hostcertificate", "acceptenv", "subsystem",
    "allowusers", "allowgroups", "denyusers", "denygroups", "setenv",
    "permitlisten", "permitopen",
}

KNOWN_SSHD_KEYWORDS = set(DEFAULTS) | {
    "authorizedkeyscommand", "authorizedkeyscommanduser", "authorizedprincipalscommand",
    "authorizedprincipalscommanduser", "authorizedprincipalsfile", "chrootdirectory",
    "exposeauthinfo", "fingerprinthash", "forcecommand", "gssapicleanupcredentials",
    "gssapikeyexchange", "gssapienablek5users", "gssapikexalgorithms",
    "gssapistrictacceptorcheck", "gssapistorecredentialsonrekey", "hostbasedusesnamefrompacketonly",
    "hostkeyagent", "include", "ipqos", "logverbose", "match", "moduliFile".lower(),
    "pamservicename", "pidfile", "printlastlog", "pubkeyauthoptions", "revokedkeys", "rdomain",
    "securitykeyprovider", "streamlocalbindmask", "streamlocalbindunlink", "trustedusercakeys",
    "unusedconnectiontimeout", "xauthlocation", "routingdomain".replace("routingdomain", "rdomain"),
}

# 폐기·이름 바뀐 지시어 → 새 이름 (None 이면 없는 지시어)
DEPRECATED_ALIASES: dict[str, str | None] = {
    "challengeresponseauthentication": "kbdinteractiveauthentication",
    "pubkeyacceptedkeytypes": "pubkeyacceptedalgorithms",
    "hostbasedacceptedkeytypes": "hostbasedacceptedalgorithms",
    "rhostsrsaauthentication": None,
    "rsaauthentication": None,
    "dsaauthentication": None,
    "uselogin": None,
    "keyregenerationinterval": None,
    "serverkeybits": None,
    "showpatchlevel": None,
    "useprivilegeseparation": None,
    "pamauthenticationviakbdint": None,
    "protocol": None,
}

MATCH_LABELS = {
    "user", "group", "host", "address", "localport", "localaddress", "rdomain",
    "sessiontype", "command", "all",
}


@dataclass
class ParseIssue:
    code: str
    message: str
    file: str
    line: int


@dataclass
class MatchBlock:
    criteria: list[tuple[str, str]]
    all_: bool
    file: str
    line: int

    def label(self) -> str:
        if self.all_:
            return "all"
        display = {"user": "User", "group": "Group", "host": "Host", "address": "Address",
                   "localport": "LocalPort", "localaddress": "LocalAddress", "rdomain": "RDomain",
                   "sessiontype": "SessionType", "command": "Command"}
        return " ".join(f"{display.get(name, name)} {pattern}" for name, pattern in self.criteria)


@dataclass
class SshdEntry:
    keyword: str          # canonical lowercase
    original: str         # as written (for deprecated note)
    value: str
    file: str
    line: int
    block: MatchBlock | None = None
    raw: str = ""


@dataclass
class SshdDoc:
    name: str
    path: str | None
    entries: list[SshdEntry] = field(default_factory=list)
    issues: list[ParseIssue] = field(default_factory=list)
    deprecated: list[SshdEntry] = field(default_factory=list)
    protocol1: list[SshdEntry] = field(default_factory=list)
    include_files: list[str] = field(default_factory=list)
    empty: bool = False
    lines: int = 0
    text: str = ""

    def add_issue(self, code: str, message: str, file: str, line: int) -> None:
        self.issues.append(ParseIssue(code, message, file, line))


def _unquote(value: str, doc: SshdDoc, file: str, line: int) -> str:
    """값 양끝의 따옴표를 벗긴다. 안 닫힌 따옴표는 이슈로 남기고 그대로 돌려준다."""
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


def _split_keyword(text: str) -> tuple[str, str] | None:
    """`Key value` · `Key=value` 를 (key, value) 로. 값이 없으면 None."""
    match = re.match(r"^([A-Za-z][A-Za-z0-9]*)(?:\s*=\s*|\s+)(.+)$", text)
    if match:
        return match.group(1), match.group(2).strip()
    return None


def _parse_match(tokens_text: str, doc: SshdDoc, file: str, line: int) -> MatchBlock:
    tokens = tokens_text.split()
    if len(tokens) == 1 and tokens[0].lower() == "all":
        return MatchBlock([], True, file, line)
    criteria: list[tuple[str, str]] = []
    index = 0
    bad = False
    while index < len(tokens):
        token = tokens[index]
        if "=" in token and token.split("=", 1)[0].lower() in MATCH_LABELS:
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
        if label == "all" or label not in MATCH_LABELS:
            bad = True
            continue
        criteria.append((label, value))
    if bad:
        doc.add_issue("parse-unknown-match-criteria", f"알 수 없는 Match 조건: {tokens_text.strip()}", file, line)
    return MatchBlock(criteria, False, file, line)


def parse_sshd_text(text: str, name: str = "<sshd_config>", path: str | None = None,
                    base_dir: Path | None = None, *, _doc: SshdDoc | None = None,
                    _depth: int = 0, _block: MatchBlock | None = None) -> SshdDoc:
    doc = _doc if _doc is not None else SshdDoc(name=name, path=path)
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
    current_block: MatchBlock | None = _block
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
                    parse_sshd_text(included, name=str(target), path=str(target),
                                    base_dir=target.resolve().parent, _doc=doc, _depth=_depth + 1,
                                    _block=current_block)
            continue
        if keyword == "match":
            current_block = _parse_match(rest, doc, name, number)
            if current_block.all_:
                current_block = None
            continue
        # 일반 지시어
        canonical = keyword
        if keyword in DEPRECATED_ALIASES:
            mapped = DEPRECATED_ALIASES[keyword]
            doc.deprecated.append(SshdEntry(keyword, original, rest, name, number, current_block, raw_line))
            if keyword == "protocol" and "1" in rest.split(","):
                doc.protocol1.append(SshdEntry(keyword, original, rest, name, number, current_block, raw_line))
            if mapped is None:
                continue
            canonical = mapped
        if canonical not in KNOWN_SSHD_KEYWORDS:
            doc.add_issue("parse-unknown-keyword", f"sshd_config 에 없는 지시어: {original}", name, number)
            continue
        value = _unquote(rest, doc, name, number)
        if canonical == "port":
            try:
                port = int(value)
                if not 1 <= port <= 65535:
                    raise ValueError
            except ValueError:
                doc.add_issue("parse-invalid-port", f"Port 값이 이상하다: {value}", name, number)
        doc.entries.append(SshdEntry(canonical, original, value, name, number, current_block, raw_line))
    return doc


def parse_sshd_file(path: str | Path) -> SshdDoc:
    p = Path(path)
    text = p.read_text(encoding="utf-8", errors="replace")
    return parse_sshd_text(text, name=p.name, path=str(p))


# ------------------------------------------------------------------ Match 평가
def _pattern_match(value: str, pattern: str, case: bool = True) -> bool:
    v = value if case else value.lower()
    p = pattern if case else pattern.lower()
    if p.startswith("/") and p.endswith("/") and len(p) > 2:
        # /regex/ 형식 (OpenSSH 는 address·host 패턴에서 정규식 허용)
        try:
            return re.search(p[1:-1], value) is not None
        except re.error:
            return False
    return fnmatch.fnmatchcase(v, p)


def pattern_list_match(value: str, spec: str, *, case: bool = True, cidr: bool = False) -> bool:
    """OpenSSH 패턴 목록 (쉼표 구분, `!` 부정) — 부정이 먼저 이긴다."""
    patterns = [p for p in spec.split(",") if p != ""]
    if not patterns:
        return False
    positive_hit = False
    has_positive = False
    for pattern in patterns:
        negated = pattern.startswith("!")
        pat = pattern[1:] if negated else pattern
        hit = False
        if cidr and "/" in pat or (cidr and pat in ("*", "any")):
            hit = _address_match(value, pat)
        else:
            hit = _pattern_match(value, pat, case=case)
        if negated and hit:
            return False
        if not negated:
            has_positive = True
            if hit:
                positive_hit = True
    return positive_hit if has_positive else True


def _address_match(value: str, pattern: str) -> bool:
    if pattern in ("*", "0.0.0.0/0", "::/0", "any"):
        return True
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return fnmatch.fnmatchcase(value, pattern)
    if "/" in pattern:
        try:
            return address in ipaddress.ip_network(pattern, strict=False)
        except ValueError:
            return False
    if "-" in pattern:
        try:
            low, high = pattern.split("-", 1)
            return ipaddress.ip_address(low) <= address <= ipaddress.ip_address(high)
        except ValueError:
            return False
    return fnmatch.fnmatchcase(value, pattern)


def evaluate_block(block: MatchBlock, ctx: dict | None) -> str:
    """'yes' | 'no' | 'unknown' — 조건은 왼쪽에서 오른쪽, 첫 실패에서 멈춘다."""
    if block.all_:
        return "yes"
    ctx = ctx or {}
    for label, pattern in block.criteria:
        if label == "user":
            if not ctx.get("user"):
                return "unknown"
            if not pattern_list_match(str(ctx["user"]), pattern, case=True):
                return "no"
        elif label == "group":
            groups = ctx.get("groups")
            if groups is None:
                return "unknown"
            if not any(pattern_list_match(str(g), pattern) for g in groups):
                return "no"
        elif label == "host":
            if not ctx.get("host"):
                return "unknown"
            if not pattern_list_match(str(ctx["host"]), pattern, case=False):
                return "no"
        elif label == "address":
            if not ctx.get("addr"):
                return "unknown"
            if not pattern_list_match(str(ctx["addr"]), pattern, cidr=True):
                return "no"
        elif label == "localport":
            if ctx.get("lport") is None:
                return "unknown"
            if not pattern_list_match(str(ctx["lport"]), pattern):
                return "no"
        elif label == "localaddress":
            if not ctx.get("laddr"):
                return "unknown"
            if not pattern_list_match(str(ctx["laddr"]), pattern, cidr=True):
                return "no"
        elif label == "rdomain":
            if ctx.get("rdomain") is None:
                return "unknown"
            if not pattern_list_match(str(ctx["rdomain"]), pattern):
                return "no"
        elif label == "sessiontype":
            if ctx.get("sessiontype") is None:
                return "unknown"
            if not pattern_list_match(str(ctx["sessiontype"]), pattern):
                return "no"
        elif label == "command":
            if ctx.get("command") is None:
                return "unknown"
            if not _pattern_match(str(ctx["command"]), pattern):
                return "no"
        else:
            return "unknown"
    return "yes"


@dataclass
class EffectiveValue:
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
class SshdEffective:
    values: dict[str, EffectiveValue]
    unevaluated: list[MatchBlock]
    duplicates: list[tuple[SshdEntry, SshdEntry]]  # (kept, shadowed)

    def __getitem__(self, key: str) -> EffectiveValue:
        return self.values[key]

    def text(self, key: str) -> str:
        return self.values[key].text

    def list(self, key: str) -> list[str]:
        return list(self.values[key].values)

    def boolean(self, key: str) -> bool:
        raw = self.text(key).strip().lower()
        return raw in ("yes", "true", "on", "1")


def parse_time(raw: str) -> int:
    """LoginGraceTime·ClientAliveInterval 값 → 초. `2m`, `1h30m`, `45s` 등."""
    text = raw.strip().lower()
    if text in ("none", "0"):
        return 0
    total = 0
    found = False
    for amount, unit in re.findall(r"(\d+)\s*([smhdw]?)", text):
        found = True
        multiplier = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}[unit]
        total += int(amount) * multiplier
    if not found:
        raise ValueError(f"시간을 읽지 못함: {raw}")
    return total


def effective_sshd(doc: SshdDoc, ctx: dict | None = None) -> SshdEffective:
    values: dict[str, EffectiveValue] = {}
    seen_nonaccum: dict[str, SshdEntry] = {}
    duplicates: list[tuple[SshdEntry, SshdEntry]] = []
    unevaluated: list[MatchBlock] = []
    unknown_seen: set[tuple[str, int]] = set()

    for entry in doc.entries:
        if entry.block is not None:
            verdict = evaluate_block(entry.block, ctx)
            if verdict == "unknown":
                key = (entry.block.file, entry.block.line)
                if key not in unknown_seen:
                    unknown_seen.add(key)
                    unevaluated.append(entry.block)
                continue
            if verdict == "no":
                continue
        key = entry.keyword
        if key in ACCUMULATE:
            if key not in values:
                values[key] = EffectiveValue(key, [entry.value], entry.file, entry.line, False)
            else:
                values[key].values.append(entry.value)
            continue
        if key in seen_nonaccum:
            duplicates.append((seen_nonaccum[key], entry))
            continue
        seen_nonaccum[key] = entry
        values[key] = EffectiveValue(key, [entry.value], entry.file, entry.line, False)

    for key, default_values in DEFAULTS.items():
        if key not in values:
            values[key] = EffectiveValue(key, list(default_values), None, None, True)
    return SshdEffective(values, unevaluated, duplicates)
