"""설정 한 벌 불러오기 — redis.conf(+include) 와 ACL 파일(aclfile · --acl) → 사용자 한 벌."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from .acl import AclUser, apply_tokens, default_user, new_user, sha256_hex
from .commands import CommandDB, load_db
from .conf import (ConfDoc, Directive, ParseIssue, effective_config, parse_config_file,
                   parse_config_text, parse_config_with_includes, split_args)


@dataclass
class AclFileDoc:
    name: str
    path: str | None = None
    raw: str = ""
    raw_lines: list[str] = field(default_factory=list)
    entries: list[AclUser] = field(default_factory=list)
    issues: list[ParseIssue] = field(default_factory=list)
    line_kinds: list[tuple[int, str, str]] = field(default_factory=list)  # (line, kind, text)
    comments: list[tuple[str, int, str]] = field(default_factory=list)
    empty: bool = False


def parse_acl_text(text: str, name: str = "users.acl", db: CommandDB | None = None,
                   pubsub_default: str = "resetchannels") -> AclFileDoc:
    """ACL 파일 한 벌. Redis 는 이 파일에 빈 줄만 허용하고 주석 줄은 거부한다."""
    db = db or load_db()
    doc = AclFileDoc(name=name, raw=text, raw_lines=text.splitlines())
    seen: dict[str, int] = {}
    nonblank = 0
    for lineno, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            doc.line_kinds.append((lineno, "blank", line))
            continue
        nonblank += 1
        if stripped.startswith("#"):
            doc.comments.append((name, lineno, line))
            doc.line_kinds.append((lineno, "comment", line))
            doc.issues.append(ParseIssue("acl-file-comment-line", name, lineno, stripped[:60],
                                         "ACL 파일의 '#' 줄 — Redis 는 'should start with user keyword' 로 읽기를 멈춘다"))
            continue
        args = split_args(line)
        if args is None:
            doc.line_kinds.append((lineno, "syntax", line))
            doc.issues.append(ParseIssue("acl-file-syntax", name, lineno, stripped[:60],
                                         "줄을 토큰으로 나누지 못했다 — Redis 는 Syntax error 로 거부한다"))
            continue
        if not args or args[0].lower() != "user" or len(args) < 2:
            doc.line_kinds.append((lineno, "bad", line))
            doc.issues.append(ParseIssue("acl-file-not-user-line", name, lineno, stripped[:60],
                                         "ACL 파일의 줄은 'user <이름> ...' 으로 시작해야 한다"))
            continue
        uname = args[1]
        if uname in seen:
            doc.line_kinds.append((lineno, "duplicate", line))
            doc.issues.append(ParseIssue("acl-file-duplicate-user", name, lineno, uname,
                                         f"'{uname}' 이 {seen[uname]}줄에 이미 있다 — Redis 는 Duplicate user 로 읽기를 멈춘다"))
            continue
        seen[uname] = lineno
        user = new_user(uname, pubsub_default)
        apply_tokens(user, args[2:], db, pubsub_default)
        user.origin = "aclfile"
        user.source = name
        user.line = lineno
        user.raw = line
        user.defined = True
        doc.entries.append(user)
        doc.line_kinds.append((lineno, "user", line))
    if nonblank == 0:
        doc.empty = True
    return doc


def parse_acl_file(path: str | Path, db: CommandDB | None = None,
                   pubsub_default: str = "resetchannels") -> AclFileDoc:
    p = Path(path).expanduser().resolve()
    data = p.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    doc = parse_acl_text(text, name=p.name, db=db, pubsub_default=pubsub_default)
    doc.path = str(p)
    return doc


@dataclass
class Bundle:
    conf: ConfDoc | None
    acl: AclFileDoc | None
    users: dict[str, AclUser]
    user_directives: list[Directive]
    issues: list[ParseIssue]
    acl_unresolved: bool = False
    aclfile_directive: Directive | None = None
    acl_from_arg: bool = False
    label: str = ""
    conf_paths: list[str] = field(default_factory=list)
    acl_path: str | None = None
    conf_count: int = 0

    @property
    def user_conf_entries(self) -> list[Directive]:
        return self.user_directives


def build_users(conf: ConfDoc | None, acl: AclFileDoc | None, db: CommandDB,
                issues: list[ParseIssue]) -> tuple[dict[str, AclUser], list[Directive]]:
    """Redis 처럼 사용자 한 벌을 만든다.

    · default 내장 사용자(on nopass ~* &* +@all)에서 시작
    · aclfile 이 있으면 그 파일의 `user` 줄이 정하고, conf 의 `user` 줄·requirepass 는 쓰이지 않는다
    · 없으면 conf 지시어를 순서대로 — requirepass 는 default 의 비밀번호를 바꾸고,
      `user` 줄은 새 사용자를 만든다 (같은 이름 둘째 줄은 Redis 7+ 가 거부)
    """
    users: dict[str, AclUser] = {"default": default_user()}
    user_directives: list[Directive] = []
    if conf is None:
        if acl is not None:
            for u in acl.entries:
                users[u.name] = u
        return users, user_directives

    eff = effective_config(conf, db)
    pubsub_default = eff.get("acl-pubsub-default", "resetchannels") or "resetchannels"
    user_directives = conf.all("user")
    requirepass = conf.last("requirepass")

    if acl is not None:
        for u in acl.entries:
            users[u.name] = u
        return users, user_directives

    defined_conf_names: set[str] = set()
    for d in conf.directives:
        if d.name == "requirepass":
            value = d.args[1] if len(d.args) > 1 else ""
            default = users["default"]
            if value == "":
                default.nopass = True
                default.passwords = []
            else:
                default.passwords = [sha256_hex(value)]
                default.nopass = False
            default.origin = "requirepass"
            default.source = d.file
            default.line = d.line
        elif d.name == "user":
            uname = d.args[1] if len(d.args) > 1 else ""
            if uname in defined_conf_names:
                issues.append(ParseIssue("file-user-duplicate", d.file, d.line, uname,
                                         f"'{uname}' 사용자 줄이 두 번 나왔다 — Redis 7+ 는 Duplicate user 로 거부한다"))
                continue
            defined_conf_names.add(uname)
            pubsub = pubsub_default
            user = new_user(uname, pubsub)
            apply_tokens(user, d.args[2:], db, pubsub)
            user.origin = "conf"
            user.source = d.file
            user.line = d.line
            user.raw = d.raw
            user.defined = True
            users[uname] = user
    return users, user_directives


def _expand_paths(paths: list[str | Path]) -> tuple[list[Path], list[Path]]:
    confs: list[Path] = []
    acls: list[Path] = []
    for item in paths:
        p = Path(item).expanduser().resolve()
        if p.is_dir():
            for child in sorted(p.iterdir()):
                if not child.is_file():
                    continue
                low = child.name.lower()
                if low.endswith(".acl"):
                    acls.append(child)
                elif low.endswith(".conf") or low.startswith("redis"):
                    confs.append(child)
        elif p.suffix.lower() == ".acl":
            acls.append(p)
        else:
            confs.append(p)
    return confs, acls


def load_bundle(paths: list[str | Path], acl_path: str | Path | None = None,
                db: CommandDB | None = None) -> Bundle:
    db = db or load_db()
    conf_paths, acl_paths = _expand_paths(paths)
    if acl_path:
        acl_paths = [Path(acl_path).expanduser().resolve()] + [a for a in acl_paths if a != Path(acl_path).expanduser().resolve()]
    issues: list[ParseIssue] = []
    conf: ConfDoc | None = None
    existing_confs: list[Path] = []
    for cp in conf_paths:
        if cp.is_file():
            existing_confs.append(cp)
        else:
            issues.append(ParseIssue("file-unreadable", cp.name, 0, str(cp), f"파일을 읽을 수 없다 — {cp}"))
    conf_paths = existing_confs
    if conf_paths:
        primary = conf_paths[0]
        conf = parse_config_file(primary, db=db)
        for extra in conf_paths[1:]:
            sub = parse_config_file(extra, db=db)
            conf.directives.extend(sub.directives)
            conf.issues.extend(sub.issues)
            conf.comments.extend(sub.comments)
            conf.includes.extend(sub.includes)
            conf.files.extend(f for f in sub.files if f not in conf.files)
            conf.files.append(extra.name)
        issues.extend(conf.issues)
    # ACL 파일 찾기: 명시 인자 > aclfile 지시어 > 디렉터리의 .acl
    acl_directive = conf.last("aclfile") if conf is not None else None
    acl: AclFileDoc | None = None
    acl_unresolved = False
    chosen_acl: Path | None = None
    acl_from_arg = False
    missing_acls = [a for a in acl_paths if not a.is_file()]
    for ma in missing_acls:
        issues.append(ParseIssue("file-unreadable", ma.name, 0, str(ma), f"파일을 읽을 수 없다 — {ma}"))
    acl_paths = [a for a in acl_paths if a.is_file()]
    if acl_paths:
        chosen_acl = acl_paths[0]
        acl_from_arg = acl_path is not None and str(chosen_acl) == str(Path(acl_path).expanduser().resolve())
    elif acl_directive is not None and len(acl_directive.args) > 1 and acl_directive.args[1]:
        target = acl_directive.args[1]
        base = Path(conf.path).parent if conf and conf.path else Path.cwd()
        cand = Path(target).expanduser()
        if not cand.is_absolute():
            cand = base / cand
        if cand.is_file():
            chosen_acl = cand.resolve()
        else:
            acl_unresolved = True
    if chosen_acl is not None:
        if chosen_acl.is_file():
            acl = parse_acl_file(chosen_acl, db=db)
            issues.extend(acl.issues)
        else:
            acl_unresolved = True
    # aclfile 이 있는데 파일을 못 찾았고 디렉터리에 .acl 이 하나 있으면 그걸 쓴다
    if acl is None and acl_unresolved and acl_paths and acl_paths[0].is_file():
        acl = parse_acl_file(acl_paths[0], db=db)
        issues.extend(acl.issues)
        acl_unresolved = False
    acl_conflict = bool(conf is not None and conf.all("user") and (acl is not None or acl_directive is not None))
    users, user_directives = build_users(conf, acl, db, issues)
    if acl is not None and conf is not None and conf.all("user"):
        issues.append(ParseIssue(
            "file-aclfile-and-user", conf.all("user")[0].file, conf.all("user")[0].line, "user",
            "Redis 가 'define either an ACL file or declare users directly ... but not both' 로 시작을 거부한다"))
    label = " + ".join([*(c.name for c in [conf] if c), *([acl.name] if acl else [])]) or "빈 입력"
    return Bundle(conf=conf, acl=acl, users=users, user_directives=user_directives,
                  issues=issues, acl_unresolved=acl_unresolved, aclfile_directive=acl_directive,
                  acl_from_arg=acl_from_arg, label=label,
                  conf_paths=[str(p) for p in conf_paths], acl_path=str(chosen_acl) if chosen_acl else None,
                  conf_count=len(conf_paths))


def load_bundle_text(conf_text: str, conf_name: str = "redis.conf", acl_text: str | None = None,
                     acl_name: str = "users.acl", include_files: dict[str, str] | None = None,
                     db: CommandDB | None = None) -> Bundle:
    db = db or load_db()
    conf = parse_config_with_includes(conf_text, conf_name, include_files or {}, db=db)
    acl = parse_acl_text(acl_text, acl_name, db=db) if acl_text is not None else None
    issues = list(conf.issues)
    if acl:
        issues.extend(acl.issues)
    if acl is not None and conf.all("user"):
        issues.append(ParseIssue("file-aclfile-and-user", conf.all("user")[0].file,
                                 conf.all("user")[0].line, "user",
                                 "Redis 가 'define either an ACL file or declare users directly ... but not both' 로 시작을 거부한다"))
    users, user_directives = build_users(conf, acl, db, issues)
    label = " + ".join([conf_name, *( [acl_name] if acl else [])])
    acl_dir = conf.last("aclfile")
    acl_unresolved = acl is None and acl_dir is not None
    return Bundle(conf=conf, acl=acl, users=users, user_directives=user_directives,
                  issues=issues, acl_unresolved=acl_unresolved,
                  aclfile_directive=acl_dir, label=label,
                  conf_count=1)
