"""Redis ACL 사용자 모델 — Redis 8.0.2 가 `ACL SETUSER` 로 받는 규칙 그대로.

· 사용자 상태(on/off · nopass · 비밀번호 SHA-256 · 키 패턴 %R/%W/%RW · 채널 · 명령 규칙 · 선택자)
· 토큰을 순서대로 적용하고 Redis 가 거부하는 자리에서 멈춘다
· 명령/키/채널 하나를 물었을 때 허용인지 거부인지 계산한다 (ACL DRYRUN 과 같은 질문)
비밀번호 원문은 어디에도 남기지 않는다 — 비교·표시에는 SHA-256 해시만 쓴다.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from functools import lru_cache

from .commands import CATEGORIES, CommandDB, CommandInfo

HEX64 = re.compile(r"^[0-9a-f]{64}$")

# 자주 쓰이는 약한 비밀번호 — 해시로도 알아본다 (원문은 비교에만 쓰고 출력하지 않는다)
COMMON_PASSWORDS = (
    "password", "password1", "password123", "redis", "redispass", "changeme", "admin",
    "admin123", "admin1234", "123456", "12345678", "123456789", "1234567890", "qwerty",
    "letmein", "secret", "secret123", "welcome", "welcome1", "root", "test", "test123",
    "default", "foobar", "foo", "bar", "abc123", "pass", "pass123", "passw0rd",
    "iloveyou", "monkey", "dragon", "master", "sunshine", "princess", "redis123",
    "redis1234", "redis-server", "myredis", "cache", "cache123", "1234", "12345", "111111",
)
COMMON_HASHES = {hashlib.sha256(p.encode()).hexdigest(): p for p in COMMON_PASSWORDS}

SANITIZE_TOKENS = {"sanitize-payload", "skip-sanitize-payload"}


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- 글롭 (Redis stringmatchlen)


def glob_match(pattern: str, string: str) -> bool:
    """Redis 의 stringmatchlen (대소문자 구분). `*` · `?` · `[a-z]` · `[^x]` · `\\x`."""
    return _glob(pattern, 0, string, 0)


@lru_cache(maxsize=65536)
def _glob(p: str, pi: int, s: str, si: int) -> bool:
    plen, slen = len(p), len(s)
    while pi < plen and si < slen:
        c = p[pi]
        if c == "*":
            while pi + 1 < plen and p[pi + 1] == "*":
                pi += 1
            if pi + 1 == plen:
                return True
            for k in range(si, slen + 1):
                if _glob(p, pi + 1, s, k):
                    return True
            return False
        if c == "?":
            pi += 1
            si += 1
            continue
        if c == "[":
            pi += 1
            negate = pi < plen and p[pi] == "^"
            if negate:
                pi += 1
            matched = False
            while True:
                if pi < plen and p[pi] == "\\" and plen - pi >= 2:
                    pi += 1
                    if p[pi] == s[si]:
                        matched = True
                elif pi < plen and p[pi] == "]":
                    break
                elif pi >= plen:
                    pi -= 1
                    break
                elif plen - pi >= 3 and p[pi + 1] == "-":
                    start, end = p[pi], p[pi + 2]
                    if start > end:
                        start, end = end, start
                    if start <= s[si] <= end:
                        matched = True
                    pi += 2
                else:
                    if p[pi] == s[si]:
                        matched = True
                pi += 1
            if negate:
                matched = not matched
            if not matched:
                return False
            si += 1
        elif c == "\\":
            if plen - pi >= 2:
                pi += 1
            if p[pi] != s[si]:
                return False
            si += 1
        else:
            if c != s[si]:
                return False
            si += 1
        pi += 1
    if si == slen:
        while pi < plen and p[pi] == "*":
            pi += 1
    return pi == plen and si == slen


# --------------------------------------------------------------------------- 모델


@dataclass
class KeyPattern:
    pattern: str
    read: bool = True
    write: bool = True
    raw: str = ""

    def token(self) -> str:
        if self.read and self.write:
            return "~" + self.pattern
        if self.read:
            return "%R~" + self.pattern
        return "%W~" + self.pattern

    def matches(self, key: str, need_write: bool) -> bool:
        if not glob_match(self.pattern, key):
            return False
        return self.write if need_write else self.read


@dataclass
class CommandRule:
    op: str            # '+' | '-'
    kind: str          # all · category · command · subcommand · firstarg
    target: str
    arg: str = ""
    raw: str = ""

    def token(self) -> str:
        if self.kind == "all":
            return self.op + "@all"
        if self.kind == "category":
            return f"{self.op}@{self.target}"
        if self.kind in ("subcommand", "firstarg"):
            return f"{self.op}{self.target}|{self.arg}"
        return self.op + self.target


@dataclass
class UserError:
    rule: str
    token: str
    message: str


@dataclass
class Selector:
    rules: list[CommandRule] = field(default_factory=list)
    allkeys: bool = False
    keys: list[KeyPattern] = field(default_factory=list)
    allchannels: bool = False
    channels: list[str] = field(default_factory=list)

    def clone(self) -> "Selector":
        return Selector([CommandRule(r.op, r.kind, r.target, r.arg, r.raw) for r in self.rules],
                        self.allkeys,
                        [KeyPattern(k.pattern, k.read, k.write, k.raw) for k in self.keys],
                        self.allchannels, list(self.channels))


@dataclass
class AclUser:
    name: str
    enabled: bool = False
    nopass: bool = False
    passwords: list[str] = field(default_factory=list)  # SHA-256 hex 만
    allkeys: bool = False
    keys: list[KeyPattern] = field(default_factory=list)
    allchannels: bool = False
    channels: list[str] = field(default_factory=list)
    rules: list[CommandRule] = field(default_factory=list)
    selectors: list[Selector] = field(default_factory=list)
    sanitize_payload: bool = True
    origin: str = "implicit"      # implicit · conf · aclfile · requirepass
    source: str = ""
    line: int = 0
    raw: str = ""
    errors: list[UserError] = field(default_factory=list)
    defined: bool = False

    # ---------------------------------------------------------------- 물음
    def all_command_rule(self) -> CommandRule | None:
        last = None
        for r in self.rules:
            if r.kind == "all":
                last = r
        return last

    def grants_all_commands(self) -> bool:
        r = self.all_command_rule()
        return bool(r and r.op == "+")

    def has_password(self) -> bool:
        return bool(self.passwords)

    def key_pattern_tokens(self) -> list[str]:
        if self.allkeys:
            return ["~*"]
        return [k.token() for k in self.keys]

    def channel_tokens(self) -> list[str]:
        if self.allchannels:
            return ["&*"]
        return ["&" + c for c in self.channels]

    def clone(self) -> "AclUser":
        u = AclUser(self.name, self.enabled, self.nopass, list(self.passwords), self.allkeys,
                    [KeyPattern(k.pattern, k.read, k.write, k.raw) for k in self.keys],
                    self.allchannels, list(self.channels),
                    [CommandRule(r.op, r.kind, r.target, r.arg, r.raw) for r in self.rules],
                    [s.clone() for s in self.selectors], self.sanitize_payload, self.origin,
                    self.source, self.line, self.raw,
                    [UserError(e.rule, e.token, e.message) for e in self.errors], self.defined)
        return u


def default_user() -> AclUser:
    """내장 default 사용자 — on nopass ~* &* +@all."""
    return AclUser(
        name="default", enabled=True, nopass=True, passwords=[], allkeys=True, keys=[],
        allchannels=True, channels=[],
        rules=[CommandRule("+", "all", "all", raw="+@all")],
        origin="implicit", sanitize_payload=True,
    )


def new_user(name: str, pubsub_default: str = "resetchannels") -> AclUser:
    """config `user` 한 줄 / acl 파일 `user` 한 줄이 시작하는 빈 사용자."""
    return AclUser(
        name=name, enabled=False, nopass=False, passwords=[], allkeys=False, keys=[],
        allchannels=(pubsub_default == "allchannels"), channels=[],
        rules=[CommandRule("-", "all", "all", raw="-@all")],
        sanitize_payload=True,
    )


# --------------------------------------------------------------------------- 토큰 적용


def apply_tokens(user: AclUser, tokens: list[str], db: CommandDB,
                 pubsub_default: str = "resetchannels") -> None:
    """Redis ACLSetUser 처럼 토큰을 순서대로 적용한다. 처음 오류에서 멈춘다."""
    selector: Selector | None = None
    for tok in tokens:
        if tok == "":
            continue
        if tok.startswith("("):
            if selector is not None:
                user.errors.append(UserError("acl-selector-unbalanced", tok, "선택자 안에서 다시 '(' 가 나왔습니다"))
                return
            selector = Selector()
            rest = tok[1:]
            if rest.endswith(")"):
                rest = rest[:-1]
                if rest:
                    _apply_one(user, selector, rest, db, in_selector=True)
                    if user.errors:
                        return
                user.selectors.append(selector)
                selector = None
                continue
            if rest:
                _apply_one(user, selector, rest, db, in_selector=True)
                if user.errors:
                    return
            continue
        if tok == ")":
            if selector is None:
                user.errors.append(UserError("acl-selector-unbalanced", tok, "닫는 ')' 만 나왔습니다"))
                return
            user.selectors.append(selector)
            selector = None
            continue
        if tok.endswith(")") and selector is not None and not tok.startswith("("):
            _apply_one(user, selector, tok[:-1], db, in_selector=True)
            if user.errors:
                return
            user.selectors.append(selector)
            selector = None
            continue
        _apply_one(user, selector, tok, db, in_selector=(selector is not None))
        if user.errors:
            return
    if selector is not None:
        user.errors.append(UserError("acl-selector-unbalanced", "(", "선택자의 '(' 가 닫히지 않았습니다"))
        return


def _apply_one(user: AclUser, selector: Selector | None, tok: str, db: CommandDB,
               in_selector: bool) -> None:
    auth_tokens = {"on", "off", "nopass", "resetpass", "reset"}
    if tok in ("on", "off"):
        if in_selector:
            _err(user, "acl-user-token-unknown", tok, "선택자 안에서는 on/off 를 쓸 수 없습니다")
            return
        user.enabled = tok == "on"
        return
    if tok == "nopass":
        if in_selector:
            _err(user, "acl-user-token-unknown", tok, "선택자 안에서는 nopass 를 쓸 수 없습니다")
            return
        user.nopass = True
        user.passwords = []
        return
    if tok == "resetpass":
        if in_selector:
            _err(user, "acl-user-token-unknown", tok, "선택자 안에서는 resetpass 를 쓸 수 없습니다")
            return
        user.nopass = False
        user.passwords = []
        return
    if tok == "reset":
        if in_selector:
            _err(user, "acl-user-token-unknown", tok, "선택자 안에서는 reset 을 쓸 수 없습니다")
            return
        user.enabled = False
        user.nopass = False
        user.passwords = []
        user.allkeys = False
        user.keys = []
        user.allchannels = False
        user.channels = []
        user.rules = [CommandRule("-", "all", "all", raw="-@all")]
        user.selectors = []
        user.sanitize_payload = True
        return
    if tok in SANITIZE_TOKENS:
        if in_selector:
            _err(user, "acl-user-token-unknown", tok, "선택자 안에서는 sanitize 깃발을 쓸 수 없습니다")
            return
        user.sanitize_payload = tok == "sanitize-payload"
        return
    if tok.startswith(">") or tok.startswith("<"):
        if in_selector:
            _err(user, "acl-user-token-unknown", tok, "선택자 안에서는 비밀번호를 쓸 수 없습니다")
            return
        pw = tok[1:]
        h = sha256_hex(pw)
        if tok.startswith(">"):
            if h not in user.passwords:
                user.passwords.append(h)
            user.nopass = False
        else:
            if h in user.passwords:
                user.passwords.remove(h)
        return
    if tok.startswith("#") or tok.startswith("!"):
        if in_selector:
            _err(user, "acl-user-token-unknown", tok, "선택자 안에서는 비밀번호를 쓸 수 없습니다")
            return
        h = tok[1:]
        if len(h) != 64 or not HEX64.match(h):
            _err(user, "acl-hash-invalid", tok,
                 "비밀번호 해시는 소문자 16진수 64자여야 합니다 — Redis 가 거부한다")
            return
        if tok.startswith("#"):
            if h not in user.passwords:
                user.passwords.append(h)
            user.nopass = False
        else:
            if h in user.passwords:
                user.passwords.remove(h)
        return

    # ---- 키 패턴
    if tok == "allkeys":
        _set_allkeys(user, selector, tok)
        return
    if tok == "resetkeys":
        t = selector if selector is not None else user
        t.allkeys = False
        t.keys = []
        return
    if tok.startswith("~"):
        _add_key(user, selector, tok[1:], True, True, tok)
        return
    m = re.match(r"^%(R|W|RW)~", tok, re.IGNORECASE)
    if m:
        flags = m.group(1).upper()
        _add_key(user, selector, tok[m.end():], "R" in flags, "W" in flags, tok)
        return

    # ---- 채널 패턴
    if tok == "allchannels":
        t = selector if selector is not None else user
        if t.channels:
            _err(user, "acl-channel-after-allchannels", tok,
                 "'&*' 뒤에는 채널 패턴을 더할 수 없습니다 — Redis 가 거부한다")
            return
        t.allchannels = True
        return
    if tok == "resetchannels":
        t = selector if selector is not None else user
        t.allchannels = False
        t.channels = []
        return
    if tok.startswith("&"):
        t = selector if selector is not None else user
        pat = tok[1:]
        if t.allchannels:
            if pat != "*":
                _err(user, "acl-channel-after-allchannels", tok,
                     "'&*' 뒤에는 채널 패턴을 더할 수 없습니다 — Redis 가 거부한다")
            return
        if not pat:
            _err(user, "acl-user-token-unknown", tok, "빈 채널 패턴")
            return
        if pat == "*":
            t.allchannels = True
            t.channels = []
        else:
            t.channels.append(pat)
        return

    # ---- 명령 규칙 (allcommands · nocommands 는 +@all · -@all 의 다른 이름)
    if tok in ("allcommands", "nocommands"):
        rules = selector.rules if selector is not None else user.rules
        rules.clear()
        rules.append(CommandRule("+" if tok == "allcommands" else "-", "all", "all", raw=tok))
        return
    if tok[0] in "+-" and len(tok) > 1:
        op, body = tok[0], tok[1:]
        rules = selector.rules if selector is not None else user.rules
        try:
            rule = _parse_command_rule(op, body, tok, db)
        except _RuleError as exc:
            _err(user, exc.rule, exc.token, exc.message)
            return
        if rule.kind == "all":
            rules.clear()
        elif rules and (rules[-1].op, rules[-1].kind, rules[-1].target, rules[-1].arg) == \
                (rule.op, rule.kind, rule.target, rule.arg):
            return
        rules.append(rule)
        return

    _err(user, "acl-user-token-unknown", tok, f"알 수 없는 토큰 '{tok}' — Redis 는 Syntax error 로 거부한다")


def _err(user: AclUser, rule: str, token: str, message: str) -> None:
    user.errors.append(UserError(rule, token, message))


def _set_allkeys(user: AclUser, selector: Selector | None, tok: str) -> None:
    t = selector if selector is not None else user
    t.allkeys = True
    t.keys = []


def _add_key(user: AclUser, selector: Selector | None, pattern: str, read: bool, write: bool, tok: str) -> None:
    t = selector if selector is not None else user
    if t.allkeys:
        if pattern != "*":
            _err(user, "acl-pattern-after-allkeys", tok,
                 "'~*' 뒤에는 키 패턴을 더할 수 없습니다 — Redis 가 거부한다")
        return
    if not pattern:
        _err(user, "acl-user-token-unknown", tok, "빈 키 패턴")
        return
    if pattern == "*" and read and write:
        t.allkeys = True
        t.keys = []
        return
    t.keys.append(KeyPattern(pattern, read, write, tok))


class _RuleError(Exception):
    def __init__(self, rule: str, token: str, message: str):
        self.rule = rule
        self.token = token
        self.message = message


def _parse_command_rule(op: str, body: str, raw: str, db: CommandDB) -> CommandRule:
    if body.lower() == "@all":
        return CommandRule(op, "all", "all", raw=raw)
    if body.startswith("@"):
        cat = body[1:].lower()
        if db.commands and cat not in CATEGORIES:
            raise _RuleError("acl-category-unknown", raw, f"모르는 카테고리 '@{cat}' — Redis 가 거부한다")
        return CommandRule(op, "category", cat, raw=raw)
    if "|" in body:
        cmd, arg = body.split("|", 1)
        cmd_l, arg_l = cmd.lower(), arg.lower()
        if db.commands and not db.has(cmd_l):
            raise _RuleError("acl-command-unknown", raw, f"Redis 에 없는 명령 '{cmd}' — Redis 가 거부한다")
        if db.is_container(cmd_l):
            if not arg_l or not db.has(f"{cmd_l}|{arg_l}"):
                raise _RuleError("acl-command-unknown", raw,
                                 f"'{cmd}' 에 없는 하위 명령 '{arg}' — Redis 가 거부한다")
            return CommandRule(op, "subcommand", cmd_l, arg_l, raw=raw)
        if arg == "":
            raise _RuleError("acl-command-unknown", raw, f"'{cmd}|' 첫 인자가 비어 있다")
        return CommandRule(op, "firstarg", cmd_l, arg, raw=raw)
    cmd_l = body.lower()
    if db.commands and not db.has(cmd_l):
        raise _RuleError("acl-command-unknown", raw, f"Redis 에 없는 명령 '{body}' — Redis 가 거부한다")
    return CommandRule(op, "command", cmd_l, raw=raw)


# --------------------------------------------------------------------------- 권한 계산


def _rule_matches(rule: CommandRule, cmd: str, sub: str | None, firstarg: str | None,
                  entry: CommandInfo | None) -> bool:
    if rule.kind == "all":
        return True
    if rule.kind == "category":
        return bool(entry and rule.target in entry.categories)
    if rule.kind == "command":
        return rule.target == cmd
    if rule.kind == "subcommand":
        return rule.target == cmd and sub == rule.arg
    if rule.kind == "firstarg":
        return rule.target == cmd and sub is None and firstarg == rule.arg
    return False


def rule_allows(rules: list[CommandRule], cmd: str, sub: str | None,
                firstarg: str | None, entry: CommandInfo | None) -> tuple[bool, CommandRule | None]:
    """규칙을 순서대로 훑어 마지막으로 맞는 규칙이 이긴다 (Redis SETUSER 적용 순서)."""
    allowed = False
    last = None
    for rule in rules:
        if _rule_matches(rule, cmd, sub, firstarg, entry):
            allowed = rule.op == "+"
            last = rule
    return allowed, last


def keys_allowed(state, keys: list[str], need_write: bool) -> tuple[bool, str]:
    """state = AclUser 또는 Selector."""
    if not keys:
        return True, ""
    if getattr(state, "allkeys", False):
        return True, "~*"
    for key in keys:
        hit = None
        for kp in getattr(state, "keys", []):
            if kp.matches(key, need_write):
                hit = kp
                break
        if hit is None:
            return False, key
    return True, ""


def channel_allowed(state, channel: str | None) -> tuple[bool, str]:
    if channel is None or channel == "":
        return True, ""
    if getattr(state, "allchannels", False):
        return True, "&*"
    for pat in getattr(state, "channels", []):
        if glob_match(pat, channel):
            return True, "&" + pat
    return False, channel


@dataclass
class CheckResult:
    allowed: bool
    reason: str            # allowed · command · key · channel · unknown-command · unknown-user · error
    detail: str = ""
    layer: str = ""        # root · selector N
    rule: str = ""         # 맞은 규칙 토큰
    entry: str = ""


def resolve_command(db: CommandDB, command: str, args: list[str] | None = None):
    """명령 + 인자 → (cmd, sub, firstarg, entry) 또는 오류 문자열."""
    if not db.commands:
        return None, "명령 표가 없어 판정하지 않는다 (확인)"
    text = command.strip().lower().lstrip("-")
    args = list(args or [])
    if "|" in text:
        cmd, sub = text.split("|", 1)
        entry = db.get(f"{cmd}|{sub}")
        if entry is None:
            if db.has(cmd):
                return None, f"'{cmd}' 에 없는 하위 명령 '{sub}'"
            return None, f"Redis 에 없는 명령 '{cmd}'"
        rest = args
        return (cmd, sub, rest[0] if rest else None, entry), None
    if not db.has(text):
        return None, f"Redis 에 없는 명령 '{command}'"
    entry = db.get(text)
    if db.is_container(text) and args:
        first = args[0].lower()
        if db.has(f"{text}|{first}"):
            sub_entry = db.get(f"{text}|{first}")
            rest = args[1:]
            return (text, first, rest[0] if rest else None, sub_entry), None
    firstarg = args[0] if args else None
    return (text, None, firstarg, entry), None


def _layer_check(rules, state, cmd, sub, firstarg, entry, keys, channel) -> CheckResult:
    ok, rule = rule_allows(rules, cmd, sub, firstarg, entry)
    rule_tok = rule.token() if rule else ""
    if not ok:
        return CheckResult(False, "command", f"명령 '{entry.name}' 권한이 없다", "", rule_tok, entry.name)
    need_write = entry.is_write
    kok, which = keys_allowed(state, keys, need_write)
    if not kok:
        return CheckResult(False, "key", f"키 '{which}' 에 {'쓰기' if need_write else '읽기'} 권한이 없다",
                           "", rule_tok, entry.name)
    cok, cwhich = channel_allowed(state, channel)
    if not cok:
        return CheckResult(False, "channel", f"채널 '{which}' 권한이 없다", "", rule_tok, entry.name)
    return CheckResult(True, "allowed", "허용", "", rule_tok, entry.name)


def check_permission(user: AclUser, db: CommandDB, command: str,
                     keys: list[str] | None = None, channel: str | None = None,
                     args: list[str] | None = None) -> CheckResult:
    """Redis `ACL DRYRUN <user> <command> ...` 과 같은 질문에 답한다."""
    if user.errors:
        return CheckResult(False, "error", f"사용자 선언에 오류가 있어 Redis 가 읽지 않는다 ({user.errors[0].rule})")
    if not user.enabled:
        return CheckResult(False, "command", f"사용자 '{user.name}' 이 꺼져 있다(off)", "", "", "")
    resolved, err = resolve_command(db, command, args)
    if err:
        return CheckResult(False, "unknown-command", err)
    cmd, sub, firstarg, entry = resolved
    keys = keys or []
    res = _layer_check(user.rules, user, cmd, sub, firstarg, entry, keys, channel)
    if res.allowed:
        res.layer = "root"
        return res
    denials = [res]
    for index, sel in enumerate(user.selectors, start=1):
        sres = _layer_check(sel.rules, sel, cmd, sub, firstarg, entry, keys, channel)
        if sres.allowed:
            sres.layer = f"selector {index}"
            return sres
        denials.append(sres)
    # 명령은 허용됐는데 키·채널에서 막힌 층이 있으면 그 이유를 먼저 보여 준다
    for want in ("key", "channel"):
        for d in denials:
            if d.reason == want:
                return d
    return res


def allowed_entries(user: AclUser, db: CommandDB) -> dict[str, bool]:
    """모든 명령(하위 포함)에 대해 이 사용자가 쓸 수 있는지 — 카테고리·관리자·위험 집계용."""
    out: dict[str, bool] = {}
    for name, entry in db.commands.items():
        cmd = entry.parent if entry.is_subcommand else name
        sub = entry.sub
        ok, _ = rule_allows(user.rules, cmd, sub, None, entry)
        if not ok:
            for sel in user.selectors:
                ok, _ = rule_allows(sel.rules, cmd, sub, None, entry)
                if ok:
                    break
        out[name] = ok
    return out


def effective_rules_text(user: AclUser) -> str:
    return " ".join(r.token() for r in user.rules)


def render_acl_line(user: AclUser) -> str:
    """`ACL LIST` 모양 한 줄."""
    parts = ["user", user.name, "on" if user.enabled else "off"]
    if user.nopass:
        parts.append("nopass")
    if not user.sanitize_payload:
        parts.append("skip-sanitize-payload")
    for h in user.passwords:
        parts.append("#" + h)
    if user.allkeys:
        parts.append("~*")
    else:
        parts.extend(k.token() for k in user.keys)
    if user.allchannels:
        parts.append("&*")
    else:
        if not user.channels:
            parts.append("resetchannels")
        else:
            parts.extend("&" + c for c in user.channels)
    parts.extend(r.token() for r in user.rules)
    for sel in user.selectors:
        inner = []
        if sel.allkeys:
            inner.append("~*")
        else:
            inner.extend(k.token() for k in sel.keys)
        if sel.allchannels:
            inner.append("&*")
        else:
            inner.append("resetchannels")
        if not any(r.kind == "all" for r in sel.rules):
            inner.append("-@all")
        inner.extend(r.token() for r in sel.rules)
        parts.append("(" + " ".join(inner) + ")")
    return " ".join(parts)


def user_fingerprint(user: AclUser) -> dict:
    """비밀번호 원문 없이(해시만으로) 사용자 뜻을 비교하기 위한 지문."""
    return {
        "enabled": user.enabled, "nopass": user.nopass,
        "passwords": sorted(user.passwords), "allkeys": user.allkeys,
        "keys": sorted((k.pattern, k.read, k.write) for k in user.keys),
        "allchannels": user.allchannels, "channels": sorted(user.channels),
        "rules": [(r.op, r.kind, r.target, r.arg) for r in user.rules],
        "selectors": [
            {"allkeys": s.allkeys, "keys": sorted((k.pattern, k.read, k.write) for k in s.keys),
             "allchannels": s.allchannels, "channels": sorted(s.channels),
             "rules": [(r.op, r.kind, r.target, r.arg) for r in s.rules]}
            for s in user.selectors
        ],
        "sanitize_payload": user.sanitize_payload,
    }
