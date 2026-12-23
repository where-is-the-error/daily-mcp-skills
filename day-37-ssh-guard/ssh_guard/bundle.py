"""한 벌의 SSH 설정 묶음(Bundle) — 서버·클라이언트·키·권한 파일을 한 세션에 담는다."""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import keys as keys_mod
from . import sshconfig as client_mod
from . import sshd as sshd_mod


@dataclass
class AkFile:
    name: str
    path: str | None
    text: str
    mode: int | None
    dir_mode: int | None
    parse: keys_mod.AuthKeysParse


@dataclass
class KhFile:
    name: str
    path: str | None
    text: str
    mode: int | None
    parse: keys_mod.KnownHostsParse


@dataclass
class KeyFile:
    name: str
    path: str | None
    text: str
    mode: int | None
    dir_mode: int | None
    kind: str                       # public | private | unknown
    public: keys_mod.PublicKey | None = None
    private: keys_mod.PrivateKeyInfo | None = None
    parse_error: tuple[str, str] | None = None
    pair_mismatch: tuple[str, str] | None = None


@dataclass
class Bundle:
    sshd: sshd_mod.SshdDoc | None = None
    sshd_path: str | None = None
    sshd_mode: int | None = None
    ssh_config: client_mod.ClientDoc | None = None
    ssh_config_path: str | None = None
    ssh_config_mode: int | None = None
    authorized_keys: list[AkFile] = field(default_factory=list)
    known_hosts: list[KhFile] = field(default_factory=list)
    keys: list[KeyFile] = field(default_factory=list)
    ctx: dict = field(default_factory=dict)

    def has_anything(self) -> bool:
        return any([self.sshd, self.ssh_config, self.authorized_keys, self.known_hosts, self.keys])

    def kinds(self) -> list[str]:
        out = []
        if self.sshd:
            out.append("sshd_config")
        if self.ssh_config:
            out.append("ssh_config")
        out.extend(f"authorized_keys×{len(self.authorized_keys)}" for _ in [0] if self.authorized_keys)
        out.extend(f"known_hosts×{len(self.known_hosts)}" for _ in [0] if self.known_hosts)
        out.extend(f"key×{len(self.keys)}" for _ in [0] if self.keys)
        return out


def now_ts(ctx: dict) -> int:
    raw = ctx.get("now")
    if isinstance(raw, (int, float)):
        return int(raw)
    if isinstance(raw, str) and raw:
        text = raw.replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            return int(datetime.now(timezone.utc).timestamp())
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp())
    return int(datetime.now(timezone.utc).timestamp())


def _file_mode(path: Path) -> int | None:
    try:
        return stat.S_IMODE(path.stat().st_mode)
    except OSError:
        return None


def _dir_mode(path: Path) -> int | None:
    parent = path.parent
    try:
        return stat.S_IMODE(parent.stat().st_mode)
    except OSError:
        return None


def _ssh_dir_mode(path: Path) -> int | None:
    if path.parent.name == ".ssh":
        return _dir_mode(path)
    return None


def load_sshd(bundle: Bundle, path: str | Path) -> sshd_mod.SshdDoc:
    p = Path(path).expanduser()
    doc = sshd_mod.parse_sshd_file(p)
    bundle.sshd = doc
    bundle.sshd_path = str(p.resolve())
    bundle.sshd_mode = _file_mode(p)
    return doc


def load_sshd_text(bundle: Bundle, text: str, name: str = "<sshd_config>") -> sshd_mod.SshdDoc:
    doc = sshd_mod.parse_sshd_text(text, name=name)
    bundle.sshd = doc
    bundle.sshd_path = None
    bundle.sshd_mode = None
    return doc


def load_ssh_config(bundle: Bundle, path: str | Path) -> client_mod.ClientDoc:
    p = Path(path).expanduser()
    doc = client_mod.parse_client_file(p)
    bundle.ssh_config = doc
    bundle.ssh_config_path = str(p.resolve())
    bundle.ssh_config_mode = _file_mode(p)
    return doc


def load_ssh_config_text(bundle: Bundle, text: str, name: str = "<ssh_config>") -> client_mod.ClientDoc:
    doc = client_mod.parse_client_text(text, name=name)
    bundle.ssh_config = doc
    bundle.ssh_config_path = None
    bundle.ssh_config_mode = None
    return doc


def load_authorized_keys(bundle: Bundle, path: str | Path) -> AkFile:
    p = Path(path).expanduser()
    text = p.read_text(encoding="utf-8", errors="replace")
    item = AkFile(name=p.name, path=str(p.resolve()), text=text, mode=_file_mode(p),
                  dir_mode=_ssh_dir_mode(p.resolve()),
                  parse=keys_mod.parse_authorized_keys_text(text))
    bundle.authorized_keys.append(item)
    return item


def load_authorized_keys_text(bundle: Bundle, text: str, name: str = "<authorized_keys>") -> AkFile:
    item = AkFile(name=name, path=None, text=text, mode=None, dir_mode=None,
                  parse=keys_mod.parse_authorized_keys_text(text))
    bundle.authorized_keys.append(item)
    return item


def load_known_hosts(bundle: Bundle, path: str | Path) -> KhFile:
    p = Path(path).expanduser()
    text = p.read_text(encoding="utf-8", errors="replace")
    item = KhFile(name=p.name, path=str(p.resolve()), text=text, mode=_file_mode(p),
                  parse=keys_mod.parse_known_hosts_text(text))
    bundle.known_hosts.append(item)
    return item


def load_known_hosts_text(bundle: Bundle, text: str, name: str = "<known_hosts>") -> KhFile:
    item = KhFile(name=name, path=None, text=text, mode=None,
                  parse=keys_mod.parse_known_hosts_text(text))
    bundle.known_hosts.append(item)
    return item


def _parse_key_text(text: str) -> tuple[str, keys_mod.PublicKey | None, keys_mod.PrivateKeyInfo | None, tuple[str, str] | None]:
    if keys_mod.looks_like_private_key(text):
        info = keys_mod.parse_private_key_text(text)
        return "private", info.public, info, None
    parsed = keys_mod.parse_public_key_line(text.strip())
    if parsed.key is not None:
        return "public", parsed.key, None, None
    return "unknown", None, None, (parsed.error_code or "key-invalid-format", parsed.error or "키를 읽지 못함")


def _attach_pair_check(item: KeyFile) -> None:
    if item.kind != "private" or not item.path:
        return
    pub_path = Path(item.path + ".pub")
    if not pub_path.exists() or item.private is None or item.private.public is None:
        return
    pub_text = pub_path.read_text(encoding="utf-8", errors="replace")
    parsed = keys_mod.parse_public_key_line(pub_text.strip())
    if parsed.key is None:
        item.pair_mismatch = (parsed.error_code or "key-invalid-format", parsed.error or "옆 .pub 를 읽지 못함")
        return
    if parsed.key.blob != item.private.public.blob:
        item.pair_mismatch = ("key-pair-mismatch", f"{pub_path.name} 지문 {parsed.key.fingerprint} ≠ 개인키의 공개부 {item.private.public.fingerprint}")


def load_key(bundle: Bundle, path: str | Path) -> KeyFile:
    p = Path(path).expanduser()
    text = p.read_text(encoding="utf-8", errors="replace")
    kind, pub, priv, err = _parse_key_text(text)
    item = KeyFile(name=p.name, path=str(p.resolve()), text=text, mode=_file_mode(p),
                   dir_mode=_ssh_dir_mode(p.resolve()), kind=kind, public=pub, private=priv, parse_error=err)
    _attach_pair_check(item)
    bundle.keys.append(item)
    return item


def load_key_text(bundle: Bundle, text: str, name: str = "<key>") -> KeyFile:
    kind, pub, priv, err = _parse_key_text(text)
    item = KeyFile(name=name, path=None, text=text, mode=None, dir_mode=None, kind=kind,
                   public=pub, private=priv, parse_error=err)
    bundle.keys.append(item)
    return item


def set_context(bundle: Bundle, **kwargs) -> dict:
    for key, value in kwargs.items():
        if value is None:
            continue
        bundle.ctx[key] = value
    return bundle.ctx


def sshd_context(ctx: dict) -> dict:
    return {
        "user": ctx.get("user"),
        "groups": ctx.get("groups"),
        "host": ctx.get("host") or ctx.get("alias"),
        "addr": ctx.get("addr"),
        "lport": ctx.get("lport"),
        "laddr": ctx.get("laddr"),
        "rdomain": ctx.get("rdomain"),
        "sessiontype": ctx.get("sessiontype"),
        "command": ctx.get("command"),
    }


def client_alias(ctx: dict) -> str:
    return str(ctx.get("alias") or ctx.get("host") or "example.invalid")


def client_context(ctx: dict) -> dict:
    return {"user": ctx.get("user"), "local_user": ctx.get("local_user"), "home": ctx.get("home")}
