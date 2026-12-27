"""Prometheus 규칙 파일을 읽는다 — 구조를 그대로 두고, 판단은 audit 에 맡긴다."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import promql as P
from .duration import DurationError, parse_duration
from .yamlutil import YamlDoc, parse_yaml

KNOWN_TOP = {"groups"}
KNOWN_GROUP = {"name", "interval", "limit", "rules", "labels", "query_offset"}
KNOWN_RULE = {"alert", "record", "expr", "for", "keep_firing_for", "labels", "annotations"}
PARTIAL_STRATEGIES = {"warn", "error"}
METRIC_NAME_RE = re.compile(r"^[a-zA-Z_:][a-zA-Z0-9_:]*$")
LABEL_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
RESERVED_LABELS = {"alertname", "__name__", "alertstate"}
COMMON_SEVERITIES = {"critical", "warning", "info", "page", "none", "emergency", "error", "debug"}


def normalize_expr(text: str) -> str:
    return " ".join(text.split())


@dataclass
class RuleEntry:
    file: str
    group: str | None
    group_index: int
    index: int
    line: int | None
    raw: object
    kind: str = "invalid"               # alert | record | invalid
    name: str | None = None
    expr_text: str | None = None
    expr: P.Node | None = None
    expr_error: P.ParseError | None = None
    for_text: str | None = None
    for_s: float | None = None
    for_error: str | None = None
    for_given: bool = False
    keep_text: str | None = None
    keep_s: float | None = None
    keep_error: str | None = None
    keep_given: bool = False
    labels: dict | None = None
    annotations: dict | None = None
    unknown_fields: list[str] = field(default_factory=list)

    @property
    def where(self) -> str:
        label = self.name or "?"
        return f"{self.file} · 그룹 {self.group or '?'} · {self.kind} {label}" + (
            f" (줄 {self.line})" if self.line else "")

    @property
    def severity(self) -> str | None:
        if isinstance(self.labels, dict):
            value = self.labels.get("severity")
            return value if isinstance(value, str) else None
        return None


@dataclass
class GroupEntry:
    file: str
    index: int
    line: int | None
    raw: object
    name: str | None = None
    name_error: str | None = None       # missing | invalid
    interval_text: str | None = None
    interval_s: float | None = None
    interval_error: str | None = None
    interval_given: bool = False
    limit: int | None = None
    limit_error: str | None = None
    query_offset_s: float | None = None
    query_offset_error: str | None = None
    query_offset_given: bool = False
    labels: object = None
    rules: list[RuleEntry] = field(default_factory=list)
    rules_error: str | None = None      # missing | not_list
    unknown_fields: list[str] = field(default_factory=list)
    partial_strategy: object = None
    partial_given: bool = False

    @property
    def where(self) -> str:
        return f"{self.file} · 그룹 {self.name or self.index}" + (f" (줄 {self.line})" if self.line else "")


@dataclass
class RuleFileEntry:
    name: str
    text: str
    yaml: YamlDoc
    groups: list[GroupEntry] = field(default_factory=list)
    top_keys: list[str] = field(default_factory=list)
    unknown_top: list[str] = field(default_factory=list)
    has_groups: bool = False
    groups_not_list: bool = False
    non_utf8: str | None = None


def _as_dict(value: object) -> dict | None:
    return value if isinstance(value, dict) else None


def _parse_duration_field(raw: dict, key: str) -> tuple[bool, str | None, float | None, str | None]:
    if key not in raw or raw[key] is None:
        return False, None, None, None
    value = raw[key]
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return True, str(value), None, f"기간이 문자열이 아니다: {value!r}"
    text = str(value)
    try:
        return True, text, parse_duration(text, allow_negative=(key == "query_offset")), None
    except DurationError as exc:
        return True, text, None, str(exc)


def load_rules_text(name: str, text: str | None, *, text_error: str | None = None) -> RuleFileEntry:
    if text is None:
        doc = YamlDoc(error=text_error or "텍스트를 읽지 못했다")
        return RuleFileEntry(name=name, text="", yaml=doc)
    doc = parse_yaml(text)
    entry = RuleFileEntry(name=name, text=text, yaml=doc)
    if doc.error:
        return entry
    if doc.data is None:
        return entry
    if not isinstance(doc.data, dict):
        return entry
    entry.top_keys = [str(k) for k in doc.data.keys()]
    entry.unknown_top = [k for k in entry.top_keys if k not in KNOWN_TOP]
    if "groups" not in doc.data:
        return entry
    entry.has_groups = True
    groups = doc.data.get("groups")
    if groups is None:
        return entry   # `groups:` 빈 값 — Prometheus 는 0개 규칙으로 읽는다
    if not isinstance(groups, list):
        entry.groups_not_list = True
        return entry
    for gi, graw in enumerate(groups):
        g = _load_group(entry, gi, graw)
        entry.groups.append(g)
    return entry


def _load_group(file: RuleFileEntry, gi: int, graw: object) -> GroupEntry:
    yaml_doc = file.yaml
    g = GroupEntry(file=file.name, index=gi, line=yaml_doc.line("groups", gi), raw=graw)
    if not isinstance(graw, dict):
        return g
    g.unknown_fields = [str(k) for k in graw.keys()
                        if k not in KNOWN_GROUP and k != "partial_response_strategy"]
    g.partial_given = "partial_response_strategy" in graw
    g.partial_strategy = graw.get("partial_response_strategy")
    # name
    if "name" not in graw or graw.get("name") is None:
        g.name_error = "missing"
    else:
        value = graw.get("name")
        if not isinstance(value, str) or not value.strip():
            g.name_error = "invalid"
        else:
            g.name = value
    # interval
    given, text, seconds, err = _parse_duration_field(graw, "interval")
    g.interval_given, g.interval_text, g.interval_s, g.interval_error = given, text, seconds, err
    # limit
    if "limit" in graw and graw.get("limit") is not None:
        value = graw.get("limit")
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            g.limit_error = f"limit={value!r}"
        else:
            g.limit = value
    # query_offset
    given, text, seconds, err = _parse_duration_field(graw, "query_offset")
    g.query_offset_given = given
    if given and err is None and seconds is not None:
        g.query_offset_s = seconds
    elif given and err is not None:
        g.query_offset_error = err
    # labels
    if "labels" in graw:
        g.labels = graw.get("labels")
    # rules
    if "rules" not in graw:
        g.rules_error = "missing"
        return g
    rules = graw.get("rules")
    if rules is None:
        g.rules_error = "missing"
        return g
    if not isinstance(rules, list):
        g.rules_error = "not_list"
        return g
    for ri, rraw in enumerate(rules):
        g.rules.append(_load_rule(file, g, ri, rraw, yaml_doc.line("groups", gi, "rules", ri)))
    return g


def _load_rule(file: RuleFileEntry, group: GroupEntry, ri: int, rraw: object, line: int | None) -> RuleEntry:
    r = RuleEntry(file=file.name, group=group.name, group_index=group.index, index=ri, line=line, raw=rraw)
    if not isinstance(rraw, dict):
        return r
    r.unknown_fields = [str(k) for k in rraw.keys() if k not in KNOWN_RULE]
    alert = rraw.get("alert")
    record = rraw.get("record")
    if alert is not None and record is not None:
        r.kind = "invalid"
    elif alert is not None:
        r.kind = "alert"
        r.name = alert if isinstance(alert, str) else None
    elif record is not None:
        r.kind = "record"
        r.name = record if isinstance(record, str) else None
    # expr
    expr = rraw.get("expr")
    if isinstance(expr, (int, float)) and not isinstance(expr, bool):
        expr = str(expr)   # Go YAML 은 숫자를 문자열 필드로 읽는다
    if isinstance(expr, str):
        r.expr_text = expr
        if expr.strip():
            try:
                r.expr = P.parse(expr)
            except P.ParseError as exc:
                r.expr_error = exc
        else:
            r.expr_error = P.ParseError("empty_expr", "식이 비어 있다", 0)
    # for / keep_firing_for
    given, text, seconds, err = _parse_duration_field(rraw, "for")
    r.for_given, r.for_text, r.for_s, r.for_error = given, text, seconds, err
    given, text, seconds, err = _parse_duration_field(rraw, "keep_firing_for")
    r.keep_given, r.keep_text, r.keep_s, r.keep_error = given, text, seconds, err
    # labels / annotations
    if "labels" in rraw:
        r.labels = rraw.get("labels") if isinstance(rraw.get("labels"), dict) else rraw.get("labels")
    if "annotations" in rraw:
        r.annotations = rraw.get("annotations") if isinstance(rraw.get("annotations"), dict) else rraw.get("annotations")
    return r
