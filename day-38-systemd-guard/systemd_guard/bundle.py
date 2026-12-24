"""유닛 묶음 — 원본 유닛 하나 + drop-in 들(+ 파일 권한 메타)."""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass, field
from pathlib import Path

from . import unitfile as U

DEFAULT_UNIT = "unit.service"


@dataclass
class Dropin:
    filename: str
    parsed: U.ParsedFile
    folder: str | None = None

    @property
    def folder_ok(self) -> bool | None:
        return self.folder

    def as_dict(self) -> dict:
        return {"filename": self.filename, "folder": self.folder, "source": self.parsed.source,
                "directives": self.parsed.directive_count}


@dataclass
class Bundle:
    unit_name: str = DEFAULT_UNIT
    name_explicit: bool = False
    main: U.ParsedFile | None = None
    dropins: list[Dropin] = field(default_factory=list)
    mode: int | None = None
    masked: bool = False
    instance: str | None = None
    context: dict = field(default_factory=dict)

    def has_anything(self) -> bool:
        return self.main is not None or bool(self.dropins) or bool(self.context)

    def resolved_unit_name(self) -> str:
        name = self.unit_name
        if self.instance is not None and "@" in name:
            prefix, rest = name.split("@", 1)
            suffix = rest[rest.index("."):] if "." in rest else ""
            return f"{prefix}@{self.instance}{suffix}"
        return name

    def set_unit_name(self, name: str) -> None:
        self.unit_name = name
        self.name_explicit = True

    def spec_context(self) -> U.SpecContext:
        ctx = U.SpecContext(unit_name=self.resolved_unit_name())
        eff = self.effective()
        wd = eff.get("WorkingDirectory")
        if wd:
            ctx.working_directory = wd
        user = eff.get("User")
        if user and user not in ("0", "root"):
            ctx.user = user
            ctx.home = f"/home/{user}"
            if (eff.get("DynamicUser") or "").strip().lower() in ("yes", "true", "1", "on"):
                ctx.home = f"/run/systemd/dynamic-uid-home/{user}"
        group = eff.get("Group")
        if group:
            ctx.group = group
        ctx.fragment_path = self.main.source if self.main else f"/etc/systemd/system/{self.unit_name}"
        for key, value in self.context.items():
            if hasattr(ctx, key):
                setattr(ctx, key, value)
        return ctx

    def dropin_applies(self, d: Dropin) -> bool:
        """systemd 가 실제로 읽는 drop-in 인지 — `*.conf` 이고 `<유닛>.d` 폴더 안이어야 한다."""
        if not d.filename.endswith(".conf"):
            return False
        expected = f"{self.unit_name}.d"
        if d.folder is not None and d.folder != expected:
            return False
        return True

    def effective(self) -> U.Effective:
        if self.main is None:
            main = U.ParsedFile(source="(없음)", kind="unit")
        else:
            main = self.main
        pairs = [(d.filename, d.parsed) for d in self.dropins if self.dropin_applies(d)]
        return U.resolve_effective(main, pairs)

    def all_files(self) -> list[U.ParsedFile]:
        files: list[U.ParsedFile] = []
        if self.main is not None:
            files.append(self.main)
        for d in sorted(self.dropins, key=lambda x: x.filename):
            files.append(d.parsed)
        return files

    def all_issues(self) -> list[U.ParseIssue]:
        issues: list[U.ParseIssue] = []
        for f in self.all_files():
            issues.extend(f.issues)
        return issues

    def summary(self) -> str:
        parts = [f"{self.resolved_unit_name()}"]
        if self.main is not None:
            parts.append(f"원본 {self.main.source} ({self.main.directive_count}개 지시어)")
        else:
            parts.append("원본 없음")
        if self.dropins:
            names = ", ".join(sorted(d.filename for d in self.dropins))
            parts.append(f"drop-in {len(self.dropins)}개 ({names})")
        if self.mode is not None:
            parts.append(f"권한 {self.mode:04o}")
        if self.masked:
            parts.append("masked")
        return " · ".join(parts)


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def load_unit_text(bundle: Bundle, text: str, name: str | None = None,
                   source: str | None = None) -> U.ParsedFile:
    if name:
        bundle.set_unit_name(name)
    src = source or bundle.unit_name
    parsed = U.parse_unit_text(text, source=src, kind="unit")
    bundle.main = parsed
    return parsed


def load_unit(bundle: Bundle, path: str | Path, name: str | None = None) -> U.ParsedFile:
    p = Path(path).expanduser()
    if not p.exists() and not p.is_symlink():
        raise FileNotFoundError(str(p))
    if name:
        bundle.set_unit_name(name)
    elif not bundle.name_explicit:
        bundle.set_unit_name(p.name)
    if p.is_symlink():
        try:
            target = os.readlink(p)
        except OSError:
            target = ""
        if target.strip() in ("/dev/null", "/dev/null "):
            bundle.masked = True
            parsed = U.ParsedFile(source=str(p), kind="unit")
            bundle.main = parsed
            return parsed
    try:
        st = p.stat()
        bundle.mode = stat.S_IMODE(st.st_mode)
    except OSError:
        pass
    parsed = U.parse_unit_text(_read_text(p), source=str(p), kind="unit")
    bundle.main = parsed
    return parsed


def load_dropin_text(bundle: Bundle, text: str, filename: str = "99-override.conf",
                     folder: str | None = None, source: str | None = None) -> U.ParsedFile:
    src = source or f"{bundle.unit_name}.d/{filename}"
    parsed = U.parse_unit_text(text, source=src, kind="dropin")
    bundle.dropins.append(Dropin(filename=filename, parsed=parsed, folder=folder))
    return parsed


def load_dropin(bundle: Bundle, path: str | Path) -> U.ParsedFile:
    p = Path(path).expanduser()
    if not p.exists():
        raise FileNotFoundError(str(p))
    folder = p.parent.name if p.parent.name.endswith(".d") else None
    if folder and not bundle.name_explicit and bundle.main is None and bundle.unit_name == DEFAULT_UNIT:
        bundle.set_unit_name(folder[:-2])
    parsed = U.parse_unit_text(_read_text(p), source=str(p), kind="dropin")
    bundle.dropins.append(Dropin(filename=p.name, parsed=parsed, folder=folder))
    return parsed


def load_dropin_dir(bundle: Bundle, folder: str | Path) -> list[U.ParsedFile]:
    """`<unit>.d/` 폴더의 `*.conf` 를 파일 이름 순서로 읽는다 (다른 이름 파일도 기록은 한다)."""
    d = Path(folder).expanduser()
    if not d.is_dir():
        raise FileNotFoundError(str(d))
    if not bundle.name_explicit and bundle.main is None and bundle.unit_name == DEFAULT_UNIT:
        bundle.set_unit_name(d.name[:-2] if d.name.endswith(".d") else d.name)
    loaded: list[U.ParsedFile] = []
    for child in sorted(d.iterdir(), key=lambda x: x.name):
        if child.is_file():
            loaded.append(load_dropin(bundle, child))
    return loaded


def dropin_in_effective(bundle: Bundle, d: Dropin) -> bool:
    return d.parsed.kind == "dropin"
