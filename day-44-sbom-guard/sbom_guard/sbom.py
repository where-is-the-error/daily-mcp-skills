"""SBOM 문서 읽기 — CycloneDX JSON · SPDX JSON(2.2/2.3) 판별과 묶음(bundle) 적재."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .jsonload import loads as json_loads

MAX_FILE_BYTES = 64 * 1024 * 1024
SCAN_SUFFIXES = {".json", ".xml", ".spdx", ".cdx", ".rdf", ".txt", ".yaml", ".yml"}


@dataclass
class SbomDoc:
    file: str
    text: str = ""
    size: int = 0
    format: str = "unknown"     # cyclonedx | spdx | spdx3 | cyclonedx-xml | spdx-tagvalue | unknown | invalid-json
    data: dict | None = None
    error: str = ""
    duplicates: list[tuple[str, str]] = field(default_factory=list)

    @property
    def spec_version(self) -> str:
        if not isinstance(self.data, dict):
            return ""
        return str(self.data.get("specVersion") or self.data.get("spdxVersion") or "")

    @property
    def is_cyclonedx(self) -> bool:
        return self.format == "cyclonedx"

    @property
    def is_spdx(self) -> bool:
        return self.format == "spdx"

    def to_dict(self) -> dict:
        return {"file": self.file, "format": self.format, "spec_version": self.spec_version,
                "size": self.size, "error": self.error, "duplicates": self.duplicates}


def _looks_like_json(text: str) -> bool:
    t = text.lstrip()
    return t.startswith("{") or t.startswith("[")


def load_text(name: str, text: str) -> SbomDoc:
    """텍스트 하나를 판별해 SbomDoc 으로."""
    doc = SbomDoc(file=name, text=text, size=len(text.encode("utf-8", "replace")))
    head = text[:4000]
    low = head.lower()
    if text.lstrip().startswith("<") and ("<bom" in low or "cyclonedx" in low):
        doc.format = "cyclonedx-xml"
        return doc
    if "SPDXVersion:" in head[:500]:
        doc.format = "spdx-tagvalue"
        return doc
    if not _looks_like_json(text):
        doc.format = "unknown"
        return doc
    try:
        value, dups = json_loads(text)
    except (json.JSONDecodeError, ValueError) as exc:
        doc.format = "invalid-json"
        doc.error = str(exc)
        return doc
    doc.duplicates = dups
    if not isinstance(value, dict):
        doc.format = "unknown"
        return doc
    doc.data = value
    ctx = value.get("@context")
    if "spdxVersion" in value and str(value.get("spdxVersion", "")).startswith("SPDX-3"):
        doc.format = "spdx3"
    elif "spdxVersion" in value:
        doc.format = "spdx"
    elif isinstance(ctx, (str, list, dict)) and "spdx" in json.dumps(ctx).lower():
        doc.format = "spdx3"
    elif ("bomFormat" in value or "specVersion" in value
          or "cyclonedx" in str(value.get("$schema", "")).lower()):
        doc.format = "cyclonedx"
    else:
        doc.format = "unknown"
    return doc


def load_file(path: Path, base: Path | None = None) -> SbomDoc:
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig", "replace")
    name = path.relative_to(base).as_posix() if base else path.name
    doc = load_text(name, text)
    return doc


@dataclass
class Bundle:
    docs: dict[str, SbomDoc] = field(default_factory=dict)
    baseline: dict[str, SbomDoc] = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)

    def has_anything(self) -> bool:
        return bool(self.docs or self.baseline)

    def has_baseline(self) -> bool:
        return bool(self.baseline)

    def add_text(self, name: str, text: str, baseline: bool = False) -> SbomDoc:
        doc = load_text(name, text)
        (self.baseline if baseline else self.docs)[name] = doc
        return doc

    def add_file(self, path: Path, base: Path | None = None, baseline: bool = False) -> SbomDoc:
        doc = load_file(path, base)
        (self.baseline if baseline else self.docs)[doc.file] = doc
        return doc

    def all_docs(self) -> list[SbomDoc]:
        return [self.docs[k] for k in sorted(self.docs)]


def _iter_files(root: Path) -> list[Path]:
    out: list[Path] = []
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        if any(part.startswith(".") for part in p.relative_to(root).parts):
            continue
        if p.suffix.lower() not in SCAN_SUFFIXES:
            continue
        if p.stat().st_size > MAX_FILE_BYTES:
            continue
        out.append(p)
    return out


def load_bundle_dir(path: Path | str) -> Bundle:
    """폴더 하나 — `baseline/` 밖은 docs, `baseline/` 안은 기준선."""
    root = Path(path).expanduser().resolve()
    if not root.exists():
        raise FileNotFoundError(f"경로가 없습니다: {root}")
    bundle = Bundle()
    if root.is_file():
        bundle.add_file(root)
        return bundle
    base_dir = root / "baseline"
    for p in _iter_files(root):
        rel = p.relative_to(root).as_posix()
        if rel.startswith("baseline/"):
            bundle.add_file(p, base_dir, baseline=True)
        else:
            bundle.add_file(p, root)
    return bundle
