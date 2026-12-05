"""Dockerfile → 사실. BuildKit 문법 일부(heredoc·RUN --mount·COPY --from)까지 읽는다.

읽는 것: 지시어 · 이어짐(\\ 줄바꿈) · 주석 · 파서 지시자(# escape=, # syntax=) ·
heredoc · JSON 형식 · 플래그(--from= 등) · 스테이지(FROM ... AS) · ARG/ENV 값과 ${} 확장.

읽지 않는 것: 셸 문법의 뜻(그건 rules.py 가 문자열로 본다), ONBUILD 로 나중에 실행될 내용,
BuildKit 의 --mount 안쪽, 베이스 이미지의 실제 내용.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .model import Arg, Dockerfile, GuardError, Instruction, Stage

KEYWORDS = {
    "FROM", "RUN", "CMD", "LABEL", "EXPOSE", "ENV", "ADD", "COPY", "ENTRYPOINT",
    "VOLUME", "USER", "WORKDIR", "ARG", "ONBUILD", "STOPSIGNAL", "HEALTHCHECK",
    "SHELL", "MAINTAINER",
}

HEREDOC_RE = re.compile(r"<<(-?)([\"']?)([A-Za-z_][A-Za-z0-9_]*)\2")
VAR_RE = re.compile(r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)(?:(:-|:\+)([^}]*))?\}|([A-Za-z_][A-Za-z0-9_]*))")
DIRECTIVE_RE = re.compile(r"^#\s*(escape|syntax|check)\s*=\s*(\S+)\s*$")


def expand(text: str, values: dict[str, str]) -> str:
    """${VAR} · ${VAR:-기본} · ${VAR:+대체} · $VAR 를 값으로 바꾼다. 모르는 이름은 그대로 둔다."""
    def repl(match: re.Match[str]) -> str:
        name = match.group(1) or match.group(4)
        op = match.group(2)
        word = match.group(3)
        if name in values:
            value = values[name]
            if op == ":+":
                return word if value else ""
            return value
        if op == ":-":
            return word or ""
        if op == ":+":
            return ""
        return match.group(0)

    return VAR_RE.sub(repl, text)


def split_flags(args: str) -> tuple[dict[str, str], str]:
    """앞머리의 --key=value · --flag 를 걷어 낸다."""
    flags: dict[str, str] = {}
    rest = args.lstrip()
    while rest.startswith("--"):
        head, _, tail = rest.partition(" ")
        if "=" in head:
            key, _, value = head.partition("=")
            flags[key[2:]] = value
        else:
            flags[head[2:]] = ""
        rest = tail.lstrip()
    return flags, rest


def as_json(text: str) -> list[str] | None:
    text = text.strip()
    if not text.startswith("["):
        return None
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return None
    if isinstance(value, list) and all(isinstance(x, str) for x in value):
        return value
    return None


def parse_env_pairs(rest: str) -> dict[str, str]:
    """ENV/ARG 의 K=V K2=V2 와 옛 형식(K 값...) 둘 다."""
    out: dict[str, str] = {}
    if "=" not in rest.split(" ")[0]:
        name, _, value = rest.partition(" ")
        return {name.strip(): value.strip()}
    for token in re.findall(r"""(?:[^\s"']+|"[^"]*"|'[^']*')+""", rest):
        if "=" not in token:
            out[token] = ""
            continue
        name, _, value = token.partition("=")
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        out[name.strip()] = value
    return out


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def _logical_lines(text: str, escape: str) -> list[tuple[int, int, str]]:
    """이어짐을 합친 논리 줄 — (첫 줄, 끝 줄, 글자). 주석·빈 줄은 건너뛴다."""
    physical = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[tuple[int, int, str]] = []
    buffer: list[str] = []
    start = 0
    for number, line in enumerate(physical, start=1):
        stripped = line.rstrip()
        if start == 0:
            if not stripped.strip() or stripped.lstrip().startswith("#"):
                continue
            start = number
        else:
            if stripped.lstrip().startswith("#"):
                continue
        continues = stripped.endswith(escape) and not stripped.endswith(escape * 2)
        if continues:
            buffer.append(stripped[: -len(escape)])
            continue
        buffer.append(line.rstrip())
        out.append((start, number, "\n".join(buffer)))
        buffer = []
        start = 0
    if buffer:
        out.append((start or len(physical), len(physical), "\n".join(buffer)))
    return out


def _take_heredoc(physical: list[str], cursor: int, args: str) -> tuple[str, int]:
    """heredoc 본문을 걷어 온다 — (본문, 다음 줄 index)."""
    body: list[str] = []
    remaining = args
    index = cursor
    while True:
        match = HEREDOC_RE.search(remaining)
        if not match or index >= len(physical):
            break
        strip_tabs = match.group(1) == "-"
        word = match.group(3)
        collected: list[str] = []
        while index < len(physical):
            line = physical[index]
            index += 1
            probe = line.lstrip("\t") if strip_tabs else line
            if probe.strip() == word:
                break
            collected.append(probe)
        body.append("\n".join(collected))
        remaining = remaining[match.end():]
    return "\n".join(body), index


def parse_text(text: str, path: str = "Dockerfile", root: Path | None = None) -> Dockerfile:
    escape = "\\"
    syntax = ""
    for line in text.splitlines()[:10]:
        match = DIRECTIVE_RE.match(line.strip())
        if not match:
            break
        if match.group(1) == "escape":
            escape = match.group(2)
        elif match.group(1) == "syntax":
            syntax = match.group(2)

    df = Dockerfile(path=path, text=text, escape=escape, syntax=syntax, root=root)
    physical = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    lines = _logical_lines(text, escape)

    skip_until = 0      # heredoc 본문으로 이미 먹은 마지막 줄 (1-based)
    stage = -1
    alias_to_stage: dict[str, int] = {}
    global_values: dict[str, str] = {}
    current: Stage | None = None
    counter = 0

    for start, end, logical in lines:
        if start <= skip_until:
            continue
        keyword, _, args = logical.strip().partition(" ")
        keyword = keyword.upper()
        args = args.strip()
        if keyword not in KEYWORDS:
            df.notes.append(f"줄 {start}: 모르는 지시어 '{keyword}' — 그대로 두었습니다")
            continue
        counter += 1
        flags: dict[str, str] = {}
        rest = args
        if keyword in {"FROM", "RUN", "COPY", "ADD", "HEALTHCHECK"}:
            flags, rest = split_flags(args)
        heredoc = ""
        if keyword in {"RUN", "COPY", "ADD"} and HEREDOC_RE.search(args):
            heredoc, next_cursor = _take_heredoc(physical, end, args)
            if next_cursor > end:
                skip_until = next_cursor
                end = next_cursor

        values = dict(global_values)
        if current is not None:
            values.update(current.args)
            values.update(current.env)

        inst = Instruction(index=counter - 1, keyword=keyword, args=rest, line=start,
                           end_line=end, stage=stage, flags=flags, raw=logical,
                           heredoc=heredoc)
        if keyword in {"RUN", "CMD", "ENTRYPOINT", "VOLUME", "SHELL", "COPY", "ADD"}:
            inst.json = as_json(rest)

        if keyword == "FROM":
            image = rest
            alias = ""
            match = re.search(r"(?i)\s+AS\s+([A-Za-z0-9_.-]+)\s*$", rest)
            if match:
                alias = match.group(1)
                image = rest[: match.start()].strip()
            image = _unquote(expand(image, values))
            stage += 1
            current = Stage(index=stage, base=image, alias=alias,
                            platform=flags.get("platform", ""), from_line=start)
            current.args = dict(current.args)
            if alias:
                alias_to_stage[alias.lower()] = stage
            if image.lower() in alias_to_stage:
                current.alias_base = alias_to_stage[image.lower()]
            df.stages.append(current)
            inst.stage = stage
        elif current is None:
            # FROM 앞 — ARG 만 의미가 있다
            if keyword == "ARG":
                for name, value in parse_env_pairs(rest).items():
                    default = value if value != "" else None
                    df.global_args.append(Arg(name=name, default=default, line=start))
                    if default is not None:
                        global_values[name] = expand(default, values)
                    else:
                        global_values.setdefault(name, global_values.get(name, ""))
        elif current is not None:
            current.instructions.append(inst)

        if current is not None:
            if keyword == "ARG":
                for name, value in parse_env_pairs(rest).items():
                    if value:
                        current.args[name] = expand(value, values)
                    else:
                        current.args.setdefault(name, "")
            elif keyword == "ENV":
                for name, value in parse_env_pairs(rest).items():
                    current.env[name] = expand(value, values)
            elif keyword == "USER":
                current.user = expand(rest.strip(), values)
                current.user_line = start
            elif keyword == "WORKDIR":
                target = expand(_unquote(rest.strip()), values)
                if target.startswith("/"):
                    current.workdir = _normpath(target)
                else:
                    current.workdir = _normpath(_joinpath(current.workdir or "/", target))
            elif keyword == "ONBUILD":
                current.onbuild.append(rest)

        df.instructions.append(inst)

    _inherit(df)
    if not df.stages:
        df.notes.append("FROM 이 없습니다 — 이미지가 아니라 Dockerfile 조각일 수 있습니다")
    return df


def _normpath(path: str) -> str:
    import posixpath
    return posixpath.normpath(path) or "/"


def _joinpath(base: str, target: str) -> str:
    return base.rstrip("/") + "/" + target if not target.startswith("/") else target


def _inherit(df: Dockerfile) -> None:
    """FROM <앞 스테이지> 면 USER·WORKDIR·ENV 를 물려받는다 (실제 빌드와 같게)."""
    for stage in df.stages:
        if stage.alias_base < 0:
            continue
        parent = df.stages[stage.alias_base]
        if not stage.user:
            stage.user = parent.user
            stage.user_line = parent.user_line
        if not stage.workdir:
            stage.workdir = parent.workdir
        merged = dict(parent.env)
        merged.update(stage.env)
        stage.env = merged


def parse_file(path: str | Path, root: Path | None = None) -> Dockerfile:
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise GuardError(f"{p} 를 읽지 못했습니다: {exc}") from exc
    if "\x00" in text[:2048]:
        raise GuardError(f"{p} 는 글자 파일이 아닙니다")
    return parse_text(text, str(p), root=root)


# ── 편의: 스테이지의 실제 값 ─────────────────────────────────────────────
def effective_user(df: Dockerfile, stage: Stage | None = None) -> str:
    stage = stage or df.final
    if stage is None:
        return ""
    return stage.user.strip()


def is_root_user(user: str) -> bool:
    text = user.strip().split(":")[0]
    return text in {"", "root", "0"}


def copy_sources(inst: Instruction) -> list[str]:
    if inst.json:
        return inst.json[:-1]
    parts = inst.args.split()
    return parts[:-1] if len(parts) > 1 else parts


def copy_dest(inst: Instruction) -> str:
    if inst.json:
        return inst.json[-1] if inst.json else ""
    parts = inst.args.split()
    return parts[-1] if parts else ""


def copies_everything(inst: Instruction) -> bool:
    """COPY . . / COPY ./ / COPY --from=x / / 처럼 컨텍스트(또는 스테이지) 전부를 옮기는가."""
    if inst.keyword not in {"COPY", "ADD"}:
        return False
    sources = copy_sources(inst)
    if not sources:
        return False
    return any(_clean_source(src) in {".", "./", "/", "*"} for src in sources)


def _clean_source(src: str) -> str:
    text = src.strip().strip("\"'")
    while text.startswith("./"):
        text = text[2:]
    return text or "."
