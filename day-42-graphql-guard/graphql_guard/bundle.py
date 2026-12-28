"""A bundle is one folder: schema.graphql · operations/**/*.graphql · baseline.graphql · policy.json."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class OperationFile:
    name: str
    text: str


@dataclass
class Bundle:
    schema_text: str | None = None
    schema_file: str = "schema.graphql"
    operations: list[OperationFile] = field(default_factory=list)
    baseline_text: str | None = None
    baseline_file: str = "baseline.graphql"
    policy_text: str | None = None
    policy_file: str = "policy.json"
    has_policy_file: bool = False
    notes: list[str] = field(default_factory=list)

    def has_anything(self) -> bool:
        return bool(self.schema_text is not None or self.operations or self.baseline_text is not None
                    or self.has_policy_file)

    def has_schema(self) -> bool:
        return self.schema_text is not None

    def summary(self) -> str:
        parts: list[str] = []
        parts.append(f"스키마 {'있음' if self.schema_text is not None else '없음'}")
        parts.append(f"오퍼레이션 파일 {len(self.operations)}개")
        parts.append(f"기준선 {'있음' if self.baseline_text is not None else '없음'}")
        parts.append(f"정책 {'있음' if self.has_policy_file else '기본값'}")
        return " · ".join(parts)

    def add_operation(self, name: str, text: str) -> None:
        for existing in self.operations:
            if existing.name == name:
                existing.text = text
                return
        self.operations.append(OperationFile(name=name, text=text))


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def load_bundle_dir(bundle: Bundle, path: Path) -> None:
    """Read a bundle folder into ``bundle`` (existing content is replaced)."""
    path = Path(path)
    bundle.schema_text = None
    bundle.schema_file = "schema.graphql"
    bundle.operations = []
    bundle.baseline_text = None
    bundle.baseline_file = "baseline.graphql"
    bundle.policy_text = None
    bundle.policy_file = "policy.json"
    bundle.has_policy_file = False

    schema_file = path / "schema.graphql"
    if schema_file.is_file():
        bundle.schema_text = _read(schema_file)
        bundle.schema_file = "schema.graphql"
    else:
        schema_dir = path / "schema"
        if schema_dir.is_dir():
            files = sorted(p for p in schema_dir.rglob("*.graphql") if p.is_file())
            if files:
                bundle.schema_text = "\n".join(_read(p) for p in files)
                bundle.schema_file = "schema/*.graphql"

    baseline_file = path / "baseline.graphql"
    if baseline_file.is_file():
        bundle.baseline_text = _read(baseline_file)
        bundle.baseline_file = "baseline.graphql"

    policy_file = path / "policy.json"
    if policy_file.is_file():
        bundle.policy_text = _read(policy_file)
        bundle.has_policy_file = True
        bundle.policy_file = "policy.json"

    ops_dir = path / "operations"
    if ops_dir.is_dir():
        for file in sorted(p for p in ops_dir.rglob("*.graphql") if p.is_file()):
            bundle.operations.append(OperationFile(name=file.relative_to(ops_dir).as_posix(), text=_read(file)))
    else:
        # flat layout: any *.graphql file beside schema.graphql (other than schema/baseline)
        for file in sorted(p for p in path.glob("*.graphql") if p.is_file()):
            if file.name in ("schema.graphql", "baseline.graphql"):
                continue
            bundle.operations.append(OperationFile(name=file.name, text=_read(file)))
