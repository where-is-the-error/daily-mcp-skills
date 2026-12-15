"""문서 속성 — 누가, 어디서, 무엇으로 만들었나.

`docProps/core.xml`(작성자·제목·저장 횟수), `docProps/app.xml`(회사·서식 경로·편집 시간),
`docProps/custom.xml`(양식이 남긴 내부 값), `settings.xml`(rsid·docVars), 미리보기 그림.
Word 의 '문서 검사 → 문서 속성 및 개인 정보'가 지우는 것들이 여기 모여 있다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from . import rules
from .model import Finding
from .ooxml import attr, walk
from .package import NS, Package

CORE = "docProps/core.xml"
APP = "docProps/app.xml"
CUSTOM = "docProps/custom.xml"
THUMBNAIL = "docProps/thumbnail.jpeg"
SETTINGS = "word/settings.xml"

DEFAULT_TITLES = {"", "document1", "제목 없음", "untitled", "무제", "새 문서"}

APP_FIELDS = ("Company", "Manager", "Template", "TotalTime", "Application", "AppVersion",
              "Pages", "Words", "Characters", "DocSecurity", "ScaleCrop", "LinksUpToDate")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


@dataclass
class Metadata:
    core: dict[str, str] = field(default_factory=dict)
    app: dict[str, str] = field(default_factory=dict)
    custom: dict[str, str] = field(default_factory=dict)
    rsid: list[str] = field(default_factory=list)
    doc_vars: dict[str, str] = field(default_factory=dict)
    thumbnail: bool = False
    core_present: bool = False
    app_present: bool = False

    def as_dict(self) -> dict:
        return {
            "core": dict(self.core),
            "app": dict(self.app),
            "custom": dict(self.custom),
            "rsid": len(self.rsid),
            "rsid_sample": self.rsid[:5],
            "doc_vars": dict(self.doc_vars),
            "thumbnail": self.thumbnail,
        }


def read_core(package: Package) -> dict[str, str]:
    if not package.has(CORE):
        return {}
    try:
        root = package.xml(CORE)
    except Exception:
        return {}
    out: dict[str, str] = {}
    for node in root:
        name = _local(node.tag)
        value = (node.text or "").strip()
        if value:
            out[name] = value
    return out


def read_app(package: Package) -> dict[str, str]:
    if not package.has(APP):
        return {}
    try:
        root = package.xml(APP)
    except Exception:
        return {}
    out: dict[str, str] = {}
    for node in root:
        name = _local(node.tag)
        if name not in APP_FIELDS:
            continue
        value = (node.text or "").strip()
        if value:
            out[name] = value
    return out


def read_custom(package: Package) -> dict[str, str]:
    if not package.has(CUSTOM):
        return {}
    try:
        root = package.xml(CUSTOM)
    except Exception:
        return {}
    out: dict[str, str] = {}
    for node in root:
        if _local(node.tag) != "property":
            continue
        name = node.get("name", "")
        value = ""
        for child in node:
            value = (child.text or "").strip() or value
        if name:
            out[name] = value
    return out


def rsids(package: Package) -> list[str]:
    found: set[str] = set()
    parts = [package.main_part] + [name for name in package.names()
                                   if name.startswith(("word/header", "word/footer"))
                                   and name.endswith(".xml")]
    for part in parts:
        if not package.has(part):
            continue
        try:
            root = package.xml(part)
        except Exception:
            continue
        for node in walk(root):
            for key, value in node.attrib.items():
                if _local(key).startswith("rsid") and value:
                    found.add(value)
    return sorted(found)


def doc_vars(package: Package) -> dict[str, str]:
    if not package.has(SETTINGS):
        return {}
    try:
        root = package.xml(SETTINGS)
    except Exception:
        return {}
    out: dict[str, str] = {}
    for node in walk(root):
        if _local(node.tag) != "docVar":
            continue
        name = attr(node, "name")
        if name:
            out[name] = attr(node, "val")
    return out


def scan(package: Package) -> Metadata:
    meta = Metadata(
        core=read_core(package),
        app=read_app(package),
        custom=read_custom(package),
        rsid=rsids(package),
        doc_vars=doc_vars(package),
        thumbnail=package.has(THUMBNAIL),
        core_present=package.has(CORE),
        app_present=package.has(APP),
    )
    return meta


def _future(value: str) -> bool:
    if not value:
        return False
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    if not stamp.tzinfo:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp > datetime.now(timezone.utc)


def report(package: Package, meta: Metadata | None = None) -> tuple[list[Finding], Metadata]:
    meta = meta or scan(package)
    found: list[Finding] = []
    subject = package.path.name
    core, app = meta.core, meta.app

    creator = core.get("creator", "")
    if creator:
        found.append(rules.finding("meta-creator", subject, "작성자가 남아 있다", creator))
    last_by = core.get("lastModifiedBy", "")
    if last_by:
        found.append(rules.finding("meta-lastby", subject, "마지막 저장자가 남아 있다", last_by))
    elif creator:
        found.append(rules.finding("meta-lastby", subject, "마지막 저장자가 남아 있다", creator))
    company = app.get("Company", "")
    if company:
        found.append(rules.finding("meta-company", subject, "회사명이 남아 있다", company))
    manager = app.get("Manager", "")
    if manager:
        found.append(rules.finding("meta-manager", subject, "관리자 이름이 남아 있다", manager))
    revision = core.get("revision", "")
    if revision.isdigit() and int(revision) > 1:
        found.append(rules.finding("meta-revision", subject,
                                   f"저장 횟수 {revision}회", "revision=" + revision))
    title = core.get("title", "")
    if title.strip().lower() in DEFAULT_TITLES:
        found.append(rules.finding("meta-title-default", subject, "제목이 기본값이다",
                                   title or "(제목 없음)"))
    keywords = core.get("keywords") or core.get("subject") or core.get("category")
    if keywords:
        found.append(rules.finding("meta-keywords", subject, "키워드·주제가 남아 있다",
                                   keywords[:60]))
    if meta.custom:
        names = ", ".join(list(meta.custom)[:3])
        found.append(rules.finding("meta-custom", subject,
                                   f"사용자 지정 속성 {len(meta.custom)}개", names))
    template = app.get("Template", "")
    if template:
        found.append(rules.finding("meta-app-template", subject,
                                   "서식 파일 경로가 남아 있다", template))
    total_time = app.get("TotalTime", "")
    if total_time.isdigit() and int(total_time) > 0:
        found.append(rules.finding("meta-total-time", subject,
                                   f"편집 시간 {total_time}분"))
    if len(meta.rsid) >= 6:
        found.append(rules.finding("meta-rsid", subject,
                                   f"편집 세션 식별자(rsid) {len(meta.rsid)}개",
                                   ", ".join(meta.rsid[:3])))
    if meta.doc_vars:
        names = ", ".join(list(meta.doc_vars)[:3])
        found.append(rules.finding("meta-docvars", subject,
                                   f"docVars {len(meta.doc_vars)}개", names))
    if meta.thumbnail:
        found.append(rules.finding("meta-thumbnail", subject,
                                   "미리보기 그림(docProps/thumbnail.jpeg)이 있다"))
    for key in ("created", "modified"):
        if _future(core.get(key, "")):
            found.append(rules.finding("meta-modified-future", subject,
                                       f"{key} 시각이 미래", core.get(key, "")))
    return found, meta


__all__ = ["Metadata", "scan", "report", "read_core", "read_app", "read_custom", "rsids",
           "doc_vars", "CORE", "APP", "CUSTOM", "THUMBNAIL", "SETTINGS", "NS"]
