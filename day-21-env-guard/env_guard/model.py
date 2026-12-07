"""env-guard 의 자료 구조.

모든 층(layer)은 '키'와 '그 키를 어떻게 알게 되었는가'만 담는다.
.env 의 값은 여기 들어오지만, 보고서로 나갈 때는 마스킹을 거친다 (report.mask_value).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


# 층의 종류 — 우선순위가 있는 것처럼 보이지만, 판정은 '어느 층에 있나'로만 한다.
EXAMPLE = "example"        # .env.example / .env.sample / .env.template
LOCAL = "local"            # .env / .env.local / .env.development (값이 있는 파일)
COMPOSE = "compose"        # docker-compose*.yml
CONFIGMAP = "configmap"    # k8s ConfigMap
SECRET = "secret"          # k8s Secret
WORKLOAD = "workload"      # k8s Deployment/StatefulSet/CronJob/Job
DOCKERFILE = "dockerfile"  # Dockerfile
WORKFLOW = "workflow"      # .github/workflows/*.yml
STORE = "store"            # 비밀 저장소의 '키 이름' 목록 (값 없음)
CODE = "code"              # 소스가 읽는 키

DOC_KINDS = (EXAMPLE,)
LOCAL_KINDS = (LOCAL,)
DECLARATION_KINDS = (EXAMPLE, LOCAL, COMPOSE, CONFIGMAP, SECRET, WORKLOAD, DOCKERFILE, WORKFLOW, STORE)


@dataclass
class Entry:
    """한 층에서 키 하나가 선언된 자리."""

    key: str
    value: str | None = None
    line: int = 0
    raw: str = ""
    flags: set[str] = field(default_factory=set)
    service: str = ""       # compose/워크로드의 서비스·컨테이너 이름
    source: str = ""        # 이 층 안에서 더 구체적인 출처 (env_from / secretKeyRef 등)

    def has(self, flag: str) -> bool:
        return flag in self.flags


@dataclass
class Layer:
    name: str
    kind: str
    path: str
    entries: list[Entry] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)

    def keys(self) -> set[str]:
        return {e.key for e in self.entries}

    def get(self, key: str) -> Entry | None:
        """마지막 선언을 돌려준다 — dotenv 구현체들이 마지막 값을 쓰기 때문."""
        for e in reversed(self.entries):
            if e.key == key:
                return e
        return None

    @property
    def is_doc(self) -> bool:
        return self.kind in DOC_KINDS


@dataclass
class Usage:
    """소스 코드가 환경변수를 읽는 자리."""

    key: str
    path: str
    line: int
    language: str
    access: str = "default"    # hard | default | check
    default: str | None = None
    scope: str = "unknown"     # top | function | unknown
    snippet: str = ""
    dynamic: bool = False


@dataclass
class SecretRef:
    """k8s 워크로드가 다른 오브젝트의 키를 가리키는 자리."""

    kind: str          # secret | configmap
    name: str          # 오브젝트 이름
    key: str = ""      # 오브젝트 안의 키 (envFrom 이면 빈 값)
    env: str = ""      # 환경변수 이름
    service: str = ""
    path: str = ""
    line: int = 0


@dataclass
class CodeNote:
    """소스에서 발견한, 키 하나로 정리되지 않는 자리 (통째 출력·동적 키·상수 비밀)."""

    kind: str            # dump | dynamic | literal | echo
    path: str
    line: int
    language: str
    key: str = ""
    value: str | None = None
    snippet: str = ""


@dataclass
class Finding:
    rule: str
    severity: str          # block | warn | info
    message: str
    path: str = ""
    line: int = 0
    key: str = ""
    layer: str = ""
    detail: str = ""

    def sort_key(self):
        order = {"block": 0, "warn": 1, "info": 2}
        return (order.get(self.severity, 3), self.path, self.line, self.rule, self.key)


@dataclass
class Project:
    root: str
    layers: list[Layer] = field(default_factory=list)
    usages: list[Usage] = field(default_factory=list)
    refs: list[SecretRef] = field(default_factory=list)
    code_notes: list[CodeNote] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    git: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def layer(self, kind: str) -> list[Layer]:
        return [l for l in self.layers if l.kind == kind]

    def docs(self) -> list[Layer]:
        return [l for l in self.layers if l.kind == EXAMPLE]

    def declared_keys(self, kinds=DECLARATION_KINDS) -> set[str]:
        out: set[str] = set()
        for l in self.layers:
            if l.kind in kinds:
                out |= l.keys()
        # envFrom·secretKeyRef 로 들어오는 이름도 '선언'이다
        out |= {r.env for r in self.refs if r.env}
        return out

    def doc_keys(self) -> set[str]:
        return self.declared_keys((EXAMPLE,))

    def local_keys(self) -> set[str]:
        return self.declared_keys((LOCAL,))

    def used_keys(self) -> set[str]:
        return {u.key for u in self.usages if not u.dynamic}
