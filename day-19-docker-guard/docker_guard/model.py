"""Dockerfile·컨텍스트·이미지 한 벌의 '사실'.

여기서는 판정하지 않는다. 무엇이 적혀 있고 무엇이 들어 있는지만 모은다.
판정은 rules.py, 점수는 audit.py, 고치기는 fix.py 가 맡는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


class GuardError(ValueError):
    """읽을 수 없거나 다룰 수 없을 때 — 이유를 그대로 보고한다."""


SEVERITY_ORDER = {"block": 0, "warn": 1, "info": 2}


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    severity: str          # block | warn | info
    area: str              # 기반 · 사용자 · 비밀 · 컨텍스트 · 설치 · 레이어 · 실행 · 이미지
    why: str               # 왜 문제인가 (사실)
    fix: str               # 어떻게 고치나
    auto: bool = False     # 기계적으로 고쳐도 뜻이 안 바뀌는가
    source: str = ""       # 참고한 공개 자료 (있으면)


@dataclass
class Finding:
    rule: Rule
    where: str
    line: int = 0
    detail: str = ""
    sample: str = ""
    stage: int = -1

    @property
    def severity(self) -> str:
        return self.rule.severity


@dataclass
class Arg:
    name: str
    default: str | None
    line: int
    stage: int = -1


@dataclass
class Instruction:
    index: int
    keyword: str
    args: str
    line: int
    end_line: int
    stage: int = -1
    flags: dict[str, str] = field(default_factory=dict)
    json: list[str] | None = None
    heredoc: str = ""
    raw: str = ""

    @property
    def text(self) -> str:
        """키워드까지 붙인 한 줄 (이어짐은 공백으로 접음)."""
        joined = " ".join(part.strip() for part in self.raw.splitlines())
        return joined

    def json_or_shell(self) -> list[str] | None:
        return self.json


@dataclass
class Stage:
    index: int
    base: str = ""
    alias: str = ""
    platform: str = ""
    from_line: int = 0
    instructions: list[Instruction] = field(default_factory=list)
    alias_base: int = -1          # FROM 이 앞 스테이지 이름이면 그 index
    user: str = ""
    user_line: int = 0
    workdir: str = ""
    env: dict[str, str] = field(default_factory=dict)
    args: dict[str, str] = field(default_factory=dict)
    onbuild: list[str] = field(default_factory=list)

    @property
    def name(self) -> str:
        return self.alias or (self.base or f"stage{self.index}")


@dataclass
class Dockerfile:
    path: str
    text: str = ""
    escape: str = "\\"
    syntax: str = ""
    instructions: list[Instruction] = field(default_factory=list)
    stages: list[Stage] = field(default_factory=list)
    global_args: list[Arg] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    parse_error: str = ""
    root: Path | None = None
    context: "Context | None" = None

    def filename(self) -> str:
        return Path(self.path).name or self.path

    @property
    def final(self) -> Stage | None:
        return self.stages[-1] if self.stages else None

    def keywords(self) -> dict[str, list[Instruction]]:
        out: dict[str, list[Instruction]] = {}
        for inst in self.instructions:
            out.setdefault(inst.keyword, []).append(inst)
        return out

    def of(self, *keywords: str) -> list[Instruction]:
        wanted = {k.upper() for k in keywords}
        return [i for i in self.instructions if i.keyword in wanted]

    def stage_of(self, inst: Instruction) -> Stage | None:
        if inst.stage < 0 or inst.stage >= len(self.stages):
            return None
        return self.stages[inst.stage]

    def global_arg_values(self) -> dict[str, str]:
        return {arg.name: (arg.default or "") for arg in self.global_args}

    def stage_arg_values(self, stage: Stage) -> dict[str, str]:
        values = dict(self.global_arg_values())
        values.update(stage.args)
        return values


@dataclass
class ContextEntry:
    path: str                 # context 루트 기준 posix 경로
    size: int = 0
    mode: int = 0
    is_dir: bool = False
    is_link: bool = False
    link_target: str = ""
    excluded: bool = False
    excluded_by: str = ""     # 마지막으로 맞은 패턴
    sent_by_default: bool = False   # Dockerfile·.dockerignore 는 지워도 간다


@dataclass
class SecretHit:
    kind: str                 # env · file · key · token · url
    name: str
    line: int = 0
    where: str = ""
    value_len: int = 0        # 값 길이만 남긴다 — 값 자체는 들고 다니지 않는다
    entropy: float = 0.0
    redacted: str = ""


@dataclass
class Context:
    path: str
    root: Path
    entries: list[ContextEntry] = field(default_factory=list)
    patterns: list[str] = field(default_factory=list)
    ignore_file: str = ""     # 읽은 .dockerignore 경로 (없으면 "")
    ignore_parsed: list[tuple[str, bool]] = field(default_factory=list)  # (패턴, 제외 여부)
    notes: list[str] = field(default_factory=list)
    dockerfile_name: str = ""

    def filename(self) -> str:
        return Path(self.path).name or self.path

    @property
    def sent(self) -> list[ContextEntry]:
        return [e for e in self.entries if not e.excluded]

    @property
    def sent_bytes(self) -> int:
        return sum(e.size for e in self.sent if not e.is_dir)

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "entries": len(self.entries),
            "sent": len(self.sent),
            "sent_bytes": self.sent_bytes,
            "patterns": len(self.patterns),
        }


@dataclass
class LayerFile:
    path: str
    size: int = 0
    mode: int = 0
    is_dir: bool = False
    is_link: bool = False
    link_target: str = ""
    whiteout: str = ""        # "" · file · opaque
    layer: int = 0
    content: bytes | None = None   # 작은 글자 파일만 (비밀 검사용)


@dataclass
class Layer:
    index: int
    digest: str = ""
    size: int = 0             # 압축 크기 (tar 안의 크기)
    created_by: str = ""
    empty: bool = False
    files: list[LayerFile] = field(default_factory=list)


@dataclass
class Image:
    path: str
    format: str = ""          # docker-save | oci
    tags: list[str] = field(default_factory=list)
    config: dict = field(default_factory=dict)
    env: dict[str, str] = field(default_factory=dict)
    user: str = ""
    entrypoint: list[str] = field(default_factory=list)
    cmd: list[str] = field(default_factory=list)
    workdir: str = ""
    exposed: list[str] = field(default_factory=list)
    labels: dict[str, str] = field(default_factory=dict)
    layers: list[Layer] = field(default_factory=list)
    history: list[dict] = field(default_factory=list)
    total_size: int = 0       # 레이어 압축 크기 합
    manifest_digests: list[str] = field(default_factory=list)  # tar 안 manifest/OCI descriptor
    digest_ok: bool | None = None
    digest_checked: int = 0
    digest_matched: int = 0
    notes: list[str] = field(default_factory=list)

    def filename(self) -> str:
        return Path(self.path).name or self.path

    def final_files(self) -> dict[str, LayerFile]:
        """레이어를 차례로 적용한 마지막 파일 시스템 (whiteout 반영)."""
        tree: dict[str, LayerFile] = {}
        for layer in self.layers:
            for item in layer.files:
                if item.whiteout == "opaque":
                    prefix = item.path.rstrip("/") + "/"
                    for key in [k for k in tree if k.startswith(prefix)]:
                        del tree[key]
                    continue
                if item.whiteout == "file":
                    tree.pop(item.path, None)
                    continue
                tree[item.path] = item
        return tree

    def all_blobs(self) -> dict[str, list[LayerFile]]:
        """경로 → 그 경로가 들어 있는 레이어들 (지워진 것 포함)."""
        out: dict[str, list[LayerFile]] = {}
        for layer in self.layers:
            for item in layer.files:
                if item.whiteout:
                    continue
                out.setdefault(item.path, []).append(item)
        return out
