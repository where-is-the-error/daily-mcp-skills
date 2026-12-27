"""Alertmanager 설정 — 매처·라우팅 트리·억제·시간 간격·알림·침묵.

라우팅 규칙은 Alertmanager `dispatch/route.go` 의 `Route.Match` 를 그대로 옮겼다:
자식 중 맞는 것을 찾고, 그 자식이 `continue: true` 가 아니면 거기서 멈춘다.
자식이 하나도 안 맞으면 그 노드 자신이 맞는다(리시버가 없으면 알림은 버려진다).
억제는 `inhibit/inhibit.go`·`inhibit/cache.go` 를 옮겼다: source·target 양쪽에 모두 맞는
알림은 서로를 억제하지 않는다(두 쪽 매치 제외). `equal` 라벨이 없는 알림은 빈 문자열로 본다.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .duration import DurationError, parse_duration
from .promql import re2_problem, regex_ok, regex_matches

LABEL_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
KNOWN_TOP = {"global", "route", "receivers", "inhibit_rules", "time_intervals", "mute_time_intervals",
             "templates", "alertmanager_config"}
KNOWN_ROUTE = {"receiver", "group_by", "group_wait", "group_interval", "repeat_interval", "match",
               "match_re", "matchers", "continue", "routes", "mute_time_intervals", "active_time_intervals"}
KNOWN_RECEIVER = {"name"} | {
    "email_configs", "pagerduty_configs", "pushover_configs", "slack_configs", "webhook_configs",
    "opsgenie_configs", "victorops_configs", "wechat_configs", "discord_configs", "msteams_configs",
    "telegram_configs", "sns_configs", "influxdb_configs", "jira_configs", "rocketchat_configs",
    "webex_configs", "mattermost_configs",
}
INTEGRATION_KEYS = KNOWN_RECEIVER - {"name"}
KNOWN_INHIBIT = {"source_matchers", "target_matchers", "equal", "source_match", "source_match_re",
                 "target_match", "target_match_re"}
DEFAULT_GROUP_WAIT = 30.0
DEFAULT_GROUP_INTERVAL = 300.0
DEFAULT_REPEAT_INTERVAL = 14400.0

_WEEKDAYS = {"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"}
_MONTHS = {"january", "february", "march", "april", "may", "june", "july", "august", "september",
           "october", "november", "december"}
_HHMM = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


# --------------------------------------------------------------------------- 매처

@dataclass
class AMMatcher:
    text: str
    name: str = ""
    op: str = "="
    value: str = ""
    error: str | None = None
    regex_ok: bool = True
    regex_problem: str | None = None
    legacy: bool = False

    def matches(self, labels: dict[str, str]) -> bool:
        if self.error:
            return False
        val = labels.get(self.name, "")
        if self.op == "=":
            return val == self.value
        if self.op == "!=":
            return val != self.value
        if self.op == "=~":
            return regex_matches(self.value, val)
        return not regex_matches(self.value, val)

    def key(self) -> tuple[str, str, str]:
        return (self.name, self.op, self.value)

    def as_dict(self) -> dict:
        d = {"name": self.name, "op": self.op, "value": self.value, "legacy": self.legacy}
        if self.error:
            d["error"] = self.error
        if not self.regex_ok:
            d["regex_problem"] = self.regex_problem
        return d


def _read_quoted(text: str, i: int) -> tuple[str, int]:
    """Go/Prometheus 스타일 쌍따옴표 문자열. 시작 위치는 여는 따옴표."""
    if text[i] != '"':
        raise ValueError("따옴표로 시작해야 한다")
    out: list[str] = []
    i += 1
    simple = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"'}
    while i < len(text):
        ch = text[i]
        if ch == '"':
            return "".join(out), i + 1
        if ch == "\\":
            i += 1
            if i >= len(text):
                raise ValueError("문자열 끝의 역슬래시")
            esc = text[i]
            if esc in simple:
                out.append(simple[esc])
            elif esc == "u" and i + 4 < len(text):
                out.append(chr(int(text[i + 1:i + 5], 16)))
                i += 4
            elif esc == "x" and i + 2 < len(text):
                out.append(chr(int(text[i + 1:i + 3], 16)))
                i += 2
            else:
                out.append(esc)
            i += 1
            continue
        out.append(ch)
        i += 1
    raise ValueError("닫는 따옴표가 없다")


def parse_matcher(text: str, *, legacy: bool = False) -> AMMatcher:
    """`name="value"` · `name=~"re"` · `name!="v"` · `name!~"re"`. 라벨 이름은 따옴표 UTF-8 도."""
    m = AMMatcher(text=str(text), legacy=legacy)
    if not isinstance(text, str):
        m.error = "매처가 문자열이 아니다"
        return m
    s = text.strip()
    if not s:
        m.error = "매처가 비어 있다"
        return m
    i = 0
    if s.startswith('"'):
        try:
            name, i = _read_quoted(s, 0)
        except ValueError as exc:
            m.error = f"라벨 이름: {exc}"
            return m
        if not name:
            m.error = "라벨 이름이 비어 있다"
            return m
    else:
        match = re.match(r"[a-zA-Z_][a-zA-Z0-9_]*", s)
        if not match:
            m.error = f"라벨 이름을 읽지 못했다: {s!r}"
            return m
        name = match.group(0)
        i = match.end()
    m.name = name
    while i < len(s) and s[i] in " \t":
        i += 1
    op = None
    for candidate in ("=~", "!~", "!=", "="):
        if s.startswith(candidate, i):
            op = candidate
            i += len(candidate)
            break
    if op is None:
        m.error = f"연산자(=, !=, =~, !~)가 없다: {s!r}"
        return m
    m.op = op
    while i < len(s) and s[i] in " \t":
        i += 1
    if i >= len(s) or s[i] != '"':
        m.error = f"매처 값은 쌍따옴표 문자열이어야 한다: {s!r}"
        return m
    try:
        value, i = _read_quoted(s, i)
    except ValueError as exc:
        m.error = f"값: {exc}"
        return m
    m.value = value
    if s[i:].strip():
        m.error = f"매처 뒤에 남은 글자가 있다: {s[i:]!r}"
        return m
    if op in ("=~", "!~"):
        ok, problem = regex_ok(value)
        m.regex_ok = ok
        if problem:
            m.regex_problem = problem
            if problem.startswith("정규식 오류"):
                m.error = problem
    return m


def matchers_from_legacy(mapping: object, *, regex: bool) -> list[AMMatcher]:
    out: list[AMMatcher] = []
    if not isinstance(mapping, dict):
        return out
    for key, value in mapping.items():
        if not isinstance(key, str) or not LABEL_NAME_RE.match(key):
            out.append(AMMatcher(text=f"{key}={value!r}", name=str(key), op="=~" if regex else "=",
                                 value=str(value), error=f"라벨 이름이 될 수 없다: {key!r}", legacy=True))
            continue
        text = f'{key}{"=~" if regex else "="}{_quote(str(value))}'
        m = parse_matcher(text, legacy=True)
        out.append(m)
    return out


def _quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


# --------------------------------------------------------------------------- 라우트

@dataclass
class AMRoute:
    path: str
    depth: int
    line: int | None
    raw: dict = field(default_factory=dict)
    receiver: str | None = None
    receiver_error: str | None = None
    matchers: list[AMMatcher] = field(default_factory=list)
    matchers_error: str | None = None
    matchers_error_detail: str = ""
    legacy_given: bool = False
    group_by: list[str] | None = None       # None = 지정 안 함(상속) · [] = 빈 목록
    group_by_all: bool = False
    group_by_error: str | None = None
    group_by_error_detail: str = ""
    group_wait_text: str | None = None
    group_wait_s: float | None = None
    group_wait_error: str | None = None
    group_interval_text: str | None = None
    group_interval_s: float | None = None
    group_interval_error: str | None = None
    repeat_interval_text: str | None = None
    repeat_interval_s: float | None = None
    repeat_interval_error: str | None = None
    interval_zero: list[str] = field(default_factory=list)
    continue_: bool = False
    continue_error: str | None = None
    mute: list[str] = field(default_factory=list)
    active: list[str] = field(default_factory=list)
    mute_error: str | None = None
    unknown_fields: list[str] = field(default_factory=list)
    children: list["AMRoute"] = field(default_factory=list)
    # 상속을 적용한 실효값
    eff_group_by: list[str] = field(default_factory=list)
    eff_group_by_all: bool = False
    eff_group_wait_s: float = DEFAULT_GROUP_WAIT
    eff_group_interval_s: float = DEFAULT_GROUP_INTERVAL
    eff_repeat_interval_s: float = DEFAULT_REPEAT_INTERVAL

    @property
    def where(self) -> str:
        label = f"receiver={self.receiver}" if self.receiver else "receiver 없음"
        cond = ", ".join(f'{m.name}{m.op}"{m.value}"' for m in self.matchers if m.error is None) or "조건 없음"
        return f"{self.path} ({cond} → {label})" + (f" 줄 {self.line}" if self.line else "")

    def matches(self, labels: dict[str, str]) -> bool:
        if self.matchers_error:
            return False
        return all(m.matches(labels) for m in self.matchers)

    def walk(self):
        yield self
        for child in self.children:
            yield from child.walk()


def _interval(raw: dict, key: str) -> tuple[str | None, float | None, str | None, bool]:
    if key not in raw or raw.get(key) is None:
        return None, None, None, False
    value = raw.get(key)
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return str(value), None, f"기간이 아니다: {value!r}", False
    text = str(value)
    try:
        return text, parse_duration(text), None, True
    except DurationError as exc:
        return text, None, str(exc), True


def _parse_route(raw: dict, path: str, depth: int, doc, prefix: tuple) -> AMRoute:
    route = AMRoute(path=path, depth=depth, line=doc.line(*prefix), raw=raw)
    route.unknown_fields = [str(k) for k in raw.keys() if k not in KNOWN_ROUTE]
    if "receiver" in raw and raw.get("receiver") is not None:
        if isinstance(raw.get("receiver"), str):
            route.receiver = raw.get("receiver")
        else:
            route.receiver_error = f"receiver 가 문자열이 아니다: {raw.get('receiver')!r}"
    # 매처
    for key, is_regex in (("match", False), ("match_re", True)):
        if key in raw and raw.get(key) is not None:
            route.legacy_given = True
            if not isinstance(raw.get(key), dict):
                route.matchers_error = "matchers_not_list"
                route.matchers_error_detail = f"`{key}` 가 매핑이 아니다"
            else:
                route.matchers.extend(matchers_from_legacy(raw.get(key), regex=is_regex))
    if "matchers" in raw and raw.get("matchers") is not None:
        value = raw.get("matchers")
        if not isinstance(value, list):
            route.matchers_error = "matchers_not_list"
            route.matchers_error_detail = f"`matchers` 가 목록이 아니다: {value!r}"
        else:
            for item in value:
                if not isinstance(item, str):
                    route.matchers.append(AMMatcher(text=repr(item), error="매처가 문자열이 아니다"))
                else:
                    route.matchers.append(parse_matcher(item))
    # group_by
    if "group_by" in raw and raw.get("group_by") is not None:
        value = raw.get("group_by")
        if not isinstance(value, list):
            route.group_by_error = "not_list"
            route.group_by_error_detail = f"`group_by` 가 목록이 아니다: {value!r}"
        else:
            names: list[str] = []
            seen: set[str] = set()
            wildcard = False
            ok = True
            for item in value:
                if not isinstance(item, str):
                    route.group_by_error = route.group_by_error or "invalid"
                    route.group_by_error_detail = route.group_by_error_detail or f"라벨 이름이 문자열이 아니다: {item!r}"
                    ok = False
                    continue
                if item == "...":
                    wildcard = True
                    continue
                if not LABEL_NAME_RE.match(item):
                    route.group_by_error = route.group_by_error or "invalid"
                    route.group_by_error_detail = route.group_by_error_detail or f"라벨 이름이 될 수 없다: {item!r}"
                    ok = False
                    continue
                if item in seen:
                    route.group_by_error = route.group_by_error or "dup"
                    route.group_by_error_detail = route.group_by_error_detail or f"같은 라벨이 두 번: {item!r}"
                    ok = False
                    continue
                seen.add(item)
                names.append(item)
            if wildcard and names:
                route.group_by_error = "wildcard_mixed"
                route.group_by_error_detail = "`...` 와 다른 라벨을 같이 썼다"
            route.group_by_all = wildcard
            route.group_by = names if wildcard is False else []
            if wildcard:
                route.group_by = None if False else []   # 전체 라벨은 group_by_all 로 표현
    for key in ("group_wait", "group_interval", "repeat_interval"):
        text, seconds, err, given = _interval(raw, key)
        if not given:
            continue
        setattr(route, f"{key}_text", text)
        if err:
            setattr(route, f"{key}_error", err)
        else:
            setattr(route, f"{key}_s", seconds)
            if key in ("group_interval", "repeat_interval") and seconds == 0:
                route.interval_zero.append(key)
    if "continue" in raw:
        if isinstance(raw.get("continue"), bool):
            route.continue_ = raw.get("continue")
        else:
            route.continue_error = f"continue 가 불리언이 아니다: {raw.get('continue')!r}"
    for key, attr in (("mute_time_intervals", "mute"), ("active_time_intervals", "active")):
        if key in raw and raw.get(key) is not None:
            value = raw.get(key)
            if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
                route.mute_error = f"`{key}` 가 문자열 목록이 아니다: {value!r}"
            else:
                setattr(route, attr, list(value))
    if "routes" in raw and raw.get("routes") is not None:
        children = raw.get("routes")
        if isinstance(children, list):
            for ci, child in enumerate(children):
                if isinstance(child, dict):
                    route.children.append(_parse_route(child, f"{path}.routes[{ci}]", depth + 1, doc,
                                                       prefix + ("routes", ci)))
                else:
                    bad = AMRoute(path=f"{path}.routes[{ci}]", depth=depth + 1, line=doc.line(*prefix, "routes", ci),
                                  raw={}, matchers_error="route_not_mapping",
                                  matchers_error_detail="자식 라우트가 매핑이 아니다")
                    route.children.append(bad)
    return route


def resolve_routes(route: AMRoute, *, parent_group_by: list[str] | None = None,
                   parent_all: bool = False, group_wait: float = DEFAULT_GROUP_WAIT,
                   group_interval: float = DEFAULT_GROUP_INTERVAL,
                   repeat_interval: float = DEFAULT_REPEAT_INTERVAL) -> None:
    """Alertmanager `dispatch.NewRoute` 처럼 부모 값을 물려준다."""
    if route.group_by_error is None and route.group_by is not None:
        own_by = list(route.group_by)
        own_all = route.group_by_all
    elif route.group_by_error in ("wildcard_mixed", "dup", "invalid") and route.group_by is not None:
        own_by = list(route.group_by)
        own_all = False
    else:
        own_by = list(parent_group_by) if parent_group_by is not None else []
        own_all = parent_all
    route.eff_group_by = own_by
    route.eff_group_by_all = own_all
    route.eff_group_wait_s = route.group_wait_s if route.group_wait_s is not None else group_wait
    route.eff_group_interval_s = (route.group_interval_s
                                  if route.group_interval_s is not None and route.group_interval_s > 0
                                  else group_interval)
    route.eff_repeat_interval_s = (route.repeat_interval_s
                                   if route.repeat_interval_s is not None and route.repeat_interval_s > 0
                                   else repeat_interval)
    for child in route.children:
        if child.matchers_error == "route_not_mapping":
            continue
        resolve_routes(child, parent_group_by=route.eff_group_by, parent_all=route.eff_group_by_all,
                       group_wait=route.eff_group_wait_s, group_interval=route.eff_group_interval_s,
                       repeat_interval=route.eff_repeat_interval_s)


def match_routes(route: AMRoute, labels: dict[str, str]) -> list[AMRoute]:
    """Alertmanager Route.Match 그대로."""
    if not route.matches(labels):
        return []
    all_matches: list[AMRoute] = []
    for child in route.children:
        matched = match_routes(child, labels)
        all_matches.extend(matched)
        if matched and not child.continue_:
            break
    if not all_matches:
        all_matches = [route]
    return all_matches


# --------------------------------------------------------------------------- 수신자·억제·시간 간격

@dataclass
class ReceiverEntry:
    name: str | None
    index: int
    line: int | None
    integrations: list[tuple[str, dict]] = field(default_factory=list)
    integration_errors: list[tuple[str, str]] = field(default_factory=list)
    unknown_keys: list[str] = field(default_factory=list)
    name_error: str | None = None
    raw: dict = field(default_factory=dict)


@dataclass
class InhibitRule:
    index: int
    line: int | None
    source: list[AMMatcher] = field(default_factory=list)
    target: list[AMMatcher] = field(default_factory=list)
    equal: list[str] = field(default_factory=list)
    equal_error: str | None = None
    legacy: bool = False
    source_given: bool = False
    target_given: bool = False
    matchers_error: str | None = None
    matchers_error_detail: str = ""
    unknown_fields: list[str] = field(default_factory=list)

    @property
    def where(self) -> str:
        src = ", ".join(m.text for m in self.source) or "(없음)"
        tgt = ", ".join(m.text for m in self.target) or "(없음)"
        return f"inhibit_rules[{self.index}] {src} → {tgt}" + (f" 줄 {self.line}" if self.line else "")

    def match_source(self, labels: dict[str, str]) -> bool:
        return bool(self.source) and all(m.matches(labels) for m in self.source)

    def match_target(self, labels: dict[str, str]) -> bool:
        return bool(self.target) and all(m.matches(labels) for m in self.target)

    def same_equalities(self, source_labels: dict[str, str], target_labels: dict[str, str]) -> bool:
        for name in self.equal:
            if source_labels.get(name, "") != target_labels.get(name, ""):
                return False
        return True


@dataclass
class TimeIntervalEntry:
    name: str | None
    index: int
    line: int | None
    time_intervals: object = None
    problems: list[str] = field(default_factory=list)
    duplicate: bool = False


@dataclass
class AMConfig:
    name: str
    text: str
    yaml: object
    top_keys: list[str] = field(default_factory=list)
    unknown_top: list[str] = field(default_factory=list)
    route: AMRoute | None = None
    route_error: str | None = None
    receivers: list[ReceiverEntry] = field(default_factory=list)
    receivers_error: str | None = None
    inhibit_rules: list[InhibitRule] = field(default_factory=list)
    inhibit_error: str | None = None
    inhibit_missing_error: str | None = None
    time_intervals: list[TimeIntervalEntry] = field(default_factory=list)
    time_interval_names: set[str] = field(default_factory=set)
    templates: object = None
    templates_error: str | None = None
    global_: dict = field(default_factory=dict)
    global_error: str | None = None
    resolve_timeout_error: str | None = None
    resolve_timeout_s: float | None = None

    @property
    def receiver_names(self) -> set[str]:
        return {r.name for r in self.receivers if r.name}

    def receiver(self, name: str | None) -> ReceiverEntry | None:
        for r in self.receivers:
            if r.name == name:
                return r
        return None


def load_alertmanager(text: str | None, name: str = "alertmanager.yml", *,
                      text_error: str | None = None) -> AMConfig:
    from .yamlutil import YamlDoc, parse_yaml
    if text is None:
        doc = YamlDoc(error=text_error or "텍스트를 읽지 못했다")
        return AMConfig(name=name, text="", yaml=doc)
    doc = parse_yaml(text)
    cfg = AMConfig(name=name, text=text, yaml=doc)
    if doc.error or not isinstance(doc.data, dict):
        return cfg
    data = doc.data
    cfg.top_keys = [str(k) for k in data.keys()]
    cfg.unknown_top = [k for k in cfg.top_keys if k not in KNOWN_TOP]
    # global
    if "global" in data and data.get("global") is not None:
        if isinstance(data.get("global"), dict):
            cfg.global_ = data.get("global")
            if "resolve_timeout" in cfg.global_ and cfg.global_.get("resolve_timeout") is not None:
                value = cfg.global_.get("resolve_timeout")
                try:
                    cfg.resolve_timeout_s = parse_duration(str(value))
                except DurationError as exc:
                    cfg.resolve_timeout_error = f"{value!r} — {exc}"
        else:
            cfg.global_error = "global 이 매핑이 아니다"
    # route
    if "route" not in data or data.get("route") is None:
        cfg.route_error = "missing"
    elif not isinstance(data.get("route"), dict):
        cfg.route_error = "not_mapping"
    else:
        cfg.route = _parse_route(data["route"], "route", 0, doc, ("route",))
        resolve_routes(cfg.route)
    # receivers
    if "receivers" not in data or data.get("receivers") is None:
        cfg.receivers_error = "missing"
    elif not isinstance(data.get("receivers"), list):
        cfg.receivers_error = "not_list"
    else:
        for ri, rraw in enumerate(data["receivers"]):
            re_entry = ReceiverEntry(name=None, index=ri, line=doc.line("receivers", ri), raw=rraw if isinstance(rraw, dict) else {})
            if not isinstance(rraw, dict):
                re_entry.name_error = "not_mapping"
                cfg.receivers.append(re_entry)
                continue
            if "name" not in rraw or rraw.get("name") is None:
                re_entry.name_error = "missing"
            elif not isinstance(rraw.get("name"), str) or not rraw.get("name"):
                re_entry.name_error = "invalid"
            else:
                re_entry.name = rraw.get("name")
            re_entry.unknown_keys = [str(k) for k in rraw.keys() if k not in KNOWN_RECEIVER]
            for key, value in rraw.items():
                if key in INTEGRATION_KEYS and value is not None:
                    if not isinstance(value, list):
                        re_entry.integration_errors.append((key, f"`{key}` 가 목록이 아니다: {value!r}"))
                        continue
                    for item in value:
                        if isinstance(item, dict):
                            re_entry.integrations.append((key, item))
                        else:
                            re_entry.integration_errors.append((key, f"`{key}` 항목이 매핑이 아니다: {item!r}"))
            cfg.receivers.append(re_entry)
    # time intervals
    seen_names: set[str] = set()
    for key in ("mute_time_intervals", "time_intervals"):
        raw_list = data.get(key)
        if raw_list is None:
            continue
        if not isinstance(raw_list, list):
            ti = TimeIntervalEntry(name=None, index=0, line=doc.line(key), time_intervals=None,
                                   problems=[f"`{key}` 가 목록이 아니다: {raw_list!r}"])
            cfg.time_intervals.append(ti)
            continue
        for ti_index, item in enumerate(raw_list):
            entry = TimeIntervalEntry(name=None, index=ti_index, line=doc.line(key, ti_index),
                                      time_intervals=item.get("time_intervals") if isinstance(item, dict) else None)
            if not isinstance(item, dict):
                entry.problems.append("시간 간격 항목이 매핑이 아니다")
                cfg.time_intervals.append(entry)
                continue
            name = item.get("name")
            if not isinstance(name, str) or not name.strip():
                entry.problems.append("`name` 이 없다")
            else:
                entry.name = name
                if name in seen_names:
                    entry.duplicate = True
                seen_names.add(name)
                cfg.time_interval_names.add(name)
            unknown = [str(k) for k in item.keys() if k not in ("name", "time_intervals")]
            if unknown:
                entry.problems.append("모르는 필드: " + ", ".join(unknown))
            entry.problems.extend(_check_time_interval_list(entry.time_intervals))
            cfg.time_intervals.append(entry)
    # inhibit_rules
    if "inhibit_rules" in data and data.get("inhibit_rules") is not None:
        rules = data.get("inhibit_rules")
        if not isinstance(rules, list):
            cfg.inhibit_error = f"inhibit_rules 가 목록이 아니다: {rules!r}"
        else:
            for ii, iraw in enumerate(rules):
                cfg.inhibit_rules.append(_load_inhibit(ii, iraw, doc.line("inhibit_rules", ii)))
    # templates
    if "templates" in data and data.get("templates") is not None:
        templates = data.get("templates")
        if not isinstance(templates, list) or not all(isinstance(x, str) for x in templates):
            cfg.templates_error = f"templates 가 경로 문자열 목록이 아니다: {templates!r}"
        else:
            cfg.templates = templates
    return cfg


def _load_inhibit(index: int, raw: object, line: int | None) -> InhibitRule:
    rule = InhibitRule(index=index, line=line)
    if not isinstance(raw, dict):
        rule.matchers_error = "not_mapping"
        rule.matchers_error_detail = "억제 규칙이 매핑이 아니다"
        return rule
    rule.unknown_fields = [str(k) for k in raw.keys() if k not in KNOWN_INHIBIT]
    for prefix in ("source", "target"):
        for key, is_regex in ((f"{prefix}_match", False), (f"{prefix}_match_re", True)):
            if key in raw and raw.get(key) is not None:
                rule.legacy = True
                target_list = rule.source if prefix == "source" else rule.target
                if not isinstance(raw.get(key), dict):
                    rule.matchers_error = rule.matchers_error or "matchers_not_list"
                    rule.matchers_error_detail = f"`{key}` 가 매핑이 아니다"
                else:
                    target_list.extend(matchers_from_legacy(raw.get(key), regex=is_regex))
                    if prefix == "source":
                        rule.source_given = True
                    else:
                        rule.target_given = True
        key = f"{prefix}_matchers"
        if key in raw and raw.get(key) is not None:
            value = raw.get(key)
            target_list = rule.source if prefix == "source" else rule.target
            if not isinstance(value, list):
                rule.matchers_error = rule.matchers_error or "matchers_not_list"
                rule.matchers_error_detail = f"`{key}` 가 목록이 아니다: {value!r}"
                continue
            for item in value:
                if not isinstance(item, str):
                    target_list.append(AMMatcher(text=repr(item), error="매처가 문자열이 아니다"))
                else:
                    target_list.append(parse_matcher(item))
            if prefix == "source":
                rule.source_given = True
            else:
                rule.target_given = True
    if "equal" in raw and raw.get("equal") is not None:
        value = raw.get("equal")
        if not isinstance(value, list):
            rule.equal_error = f"equal 이 목록이 아니다: {value!r}"
        else:
            for item in value:
                if not isinstance(item, str) or not LABEL_NAME_RE.match(item):
                    rule.equal_error = f"equal 의 라벨 이름이 될 수 없다: {item!r}"
                    break
                rule.equal.append(item)
    return rule


def _check_time_interval_list(value: object) -> list[str]:
    problems: list[str] = []
    if value is None:
        return ["`time_intervals` 가 없다"]
    if not isinstance(value, list):
        return [f"`time_intervals` 가 목록이 아니다: {value!r}"]
    if not value:
        return ["`time_intervals` 가 비어 있다"]
    for item in value:
        if not isinstance(item, dict):
            problems.append("시간 항목이 매핑이 아니다")
            continue
        for key in ("start_time", "end_time"):
            pass
        times = item.get("times")
        if times is not None:
            if not isinstance(times, list):
                problems.append("`times` 가 목록이 아니다")
            else:
                for t in times:
                    if not isinstance(t, dict):
                        problems.append("`times` 항목이 매핑이 아니다")
                        continue
                    for key in ("start_time", "end_time"):
                        val = t.get(key)
                        if val is not None and not (isinstance(val, str) and _HHMM.match(val)):
                            problems.append(f"시각 형식이 아니다(HH:MM): {key}={val!r}")
        weekdays = item.get("weekdays")
        if weekdays is not None:
            if not isinstance(weekdays, list):
                problems.append("`weekdays` 가 목록이 아니다")
            else:
                for w in weekdays:
                    if not isinstance(w, str):
                        problems.append(f"요일이 문자열이 아니다: {w!r}")
                        continue
                    parts = w.lower().split(":")
                    if len(parts) > 2 or any(p not in _WEEKDAYS for p in parts):
                        problems.append(f"요일 이름을 알 수 없다: {w!r}")
        months = item.get("months")
        if months is not None and not isinstance(months, list):
            problems.append("`months` 가 목록이 아니다")
        days = item.get("days_of_month")
        if days is not None:
            if not isinstance(days, list):
                problems.append("`days_of_month` 가 목록이 아니다")
            else:
                for d in days:
                    if not isinstance(d, str):
                        problems.append(f"일이 문자열이 아니다: {d!r}")
                        continue
                    parts = d.split(":")
                    try:
                        nums = [int(x) for x in parts]
                    except ValueError:
                        problems.append(f"일 형식을 알 수 없다: {d!r}")
                        continue
                    if len(nums) > 2 or any(n < 1 or n > 31 for n in nums):
                        problems.append(f"일이 1~31 밖이다: {d!r}")
        extra = [str(k) for k in item.keys() if k not in ("times", "weekdays", "days_of_month", "months", "years", "location")]
        if extra:
            problems.append("모르는 필드: " + ", ".join(extra))
    return problems


# --------------------------------------------------------------------------- 알림·침묵

@dataclass
class AlertItem:
    index: int
    labels: dict[str, str]
    state: str = "firing"            # firing | pending
    active_at: str | None = None
    error: str | None = None         # not_mapping | no_alertname
    raw: object = None

    @property
    def fingerprint(self) -> str:
        blob = ",".join(f"{k}={v}" for k, v in sorted(self.labels.items()))
        return hashlib.sha1(blob.encode()).hexdigest()[:12]

    @property
    def alertname(self) -> str:
        return self.labels.get("alertname", "")

    @property
    def where(self) -> str:
        name = self.alertname or f"#{self.index}"
        return f"alert[{self.index}] {name}" + (f" ({self.fingerprint})" if self.labels else "")


def _label_str(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def load_alerts_data(data: object, doc_lines: dict | None = None) -> tuple[list[AlertItem], str | None]:
    """알림 목록 — 최상위 목록 또는 `alerts:` 목록. 반환: (알림, 목록 오류)."""
    if data is None:
        return [], None
    if isinstance(data, dict):
        if "alerts" not in data:
            return [], "not_list"
        data = data.get("alerts")
    if not isinstance(data, list):
        return [], "not_list"
    alerts: list[AlertItem] = []
    for index, raw in enumerate(data):
        if not isinstance(raw, dict):
            alerts.append(AlertItem(index=index, labels={}, error="not_mapping", raw=raw))
            continue
        labels_raw = raw.get("labels")
        labels: dict[str, str] = {}
        if "labels" in raw and raw.get("labels") is not None:
            if not isinstance(labels_raw, dict):
                alerts.append(AlertItem(index=index, labels={}, error="no_alertname", raw=raw))
                continue
            labels = {str(k): _label_str(v) for k, v in labels_raw.items()}
        for key, value in raw.items():
            if key in ("labels", "state", "activeAt", "startsAt", "endsAt", "generatorURL", "annotations", "value"):
                continue
            if isinstance(value, (str, int, float, bool)) and key not in labels:
                labels[str(key)] = _label_str(value)
        state = raw.get("state", "firing")
        state = str(state).lower() if state is not None else "firing"
        item = AlertItem(index=index, labels=labels, state=state, active_at=raw.get("activeAt"), raw=raw)
        if not labels.get("alertname"):
            item.error = "no_alertname"
        alerts.append(item)
    return alerts, None


@dataclass
class SilenceItem:
    index: int
    matchers: list[AMMatcher] = field(default_factory=list)
    starts_at: float | None = None
    ends_at: float | None = None
    starts_text: str | None = None
    ends_text: str | None = None
    created_by: str = ""
    comment: str = ""
    id: str = ""
    error: str | None = None
    error_detail: str = ""

    @property
    def where(self) -> str:
        return f"silence[{self.index}]" + (f" {self.id}" if self.id else "")

    def active_at(self, now: float) -> bool:
        if self.error or self.starts_at is None or self.ends_at is None:
            return False
        return self.starts_at <= now < self.ends_at

    def matches(self, labels: dict[str, str]) -> bool:
        if self.error or not self.matchers:
            return False
        return all(m.matches(labels) for m in self.matchers)


def parse_rfc3339(text: object) -> tuple[float | None, str | None]:
    if isinstance(text, datetime):
        dt = text
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp(), None
    if not isinstance(text, str) or not text.strip():
        return None, f"시각이 비어 있거나 문자열이 아니다: {text!r}"
    raw = text.strip()
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None, f"RFC3339 시각으로 읽지 못했다: {text!r}"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp(), None


def load_silences_data(data: object) -> tuple[list[SilenceItem], str | None]:
    if data is None:
        return [], None
    if isinstance(data, dict):
        if "silences" not in data:
            return [], "not_list"
        data = data.get("silences")
    if not isinstance(data, list):
        return [], "not_list"
    silences: list[SilenceItem] = []
    for index, raw in enumerate(data):
        item = SilenceItem(index=index)
        silences.append(item)
        if not isinstance(raw, dict):
            item.error = "invalid"
            item.error_detail = "침묵 항목이 매핑이 아니다"
            continue
        item.id = str(raw.get("id") or "")
        item.created_by = str(raw.get("createdBy") or "")
        item.comment = str(raw.get("comment") or "")
        matchers_raw = raw.get("matchers")
        if matchers_raw is None:
            item.error = "invalid"
            item.error_detail = "matchers 가 없다"
            continue
        if not isinstance(matchers_raw, list):
            item.error = "invalid"
            item.error_detail = f"matchers 가 목록이 아니다: {matchers_raw!r}"
            continue
        for mraw in matchers_raw:
            if isinstance(mraw, str):
                item.matchers.append(parse_matcher(mraw))
            elif isinstance(mraw, dict):
                name = str(mraw.get("name") or "")
                value = str(mraw.get("value") or "")
                is_regex = bool(mraw.get("isRegex", False))
                is_equal = bool(mraw.get("isEqual", True))
                op = "=~" if (is_regex and is_equal) else "!~" if is_regex else "=" if is_equal else "!="
                item.matchers.append(parse_matcher(f"{name}{op}{_quote(value)}"))
            else:
                item.matchers.append(AMMatcher(text=repr(mraw), error="매처가 문자열이 아니다"))
        bad = [m for m in item.matchers if m.error]
        if bad:
            item.error = "invalid"
            item.error_detail = bad[0].error or "매처 오류"
        starts_text = raw.get("startsAt")
        ends_text = raw.get("endsAt")
        item.starts_text = (starts_text.isoformat() if isinstance(starts_text, datetime)
                            else starts_text if isinstance(starts_text, str) else None)
        item.ends_text = (ends_text.isoformat() if isinstance(ends_text, datetime)
                          else ends_text if isinstance(ends_text, str) else None)
        starts, err = parse_rfc3339(starts_text)
        if err:
            item.error = item.error or "invalid"
            item.error_detail = item.error_detail or f"startsAt: {err}"
        item.starts_at = starts
        ends, err = parse_rfc3339(ends_text)
        if err:
            item.error = item.error or "invalid"
            item.error_detail = item.error_detail or f"endsAt: {err}"
        item.ends_at = ends
    return silences, None


# --------------------------------------------------------------------------- 시뮬레이션

@dataclass
class RouteMatch:
    route_path: str
    receiver: str | None
    group_labels: dict[str, str]
    group_key: str
    group_wait_s: float
    group_interval_s: float
    repeat_interval_s: float
    is_root: bool


@dataclass
class AlertResult:
    alert: AlertItem
    matches: list[RouteMatch] = field(default_factory=list)
    silenced_by: list[str] = field(default_factory=list)
    inhibited_by: list[int] = field(default_factory=list)
    inhibited_rules: list[int] = field(default_factory=list)

    @property
    def receivers(self) -> list[str]:
        out: list[str] = []
        for m in self.matches:
            if m.receiver and m.receiver not in out:
                out.append(m.receiver)
        return out

    @property
    def silenced(self) -> bool:
        return bool(self.silenced_by)

    @property
    def inhibited(self) -> bool:
        return bool(self.inhibited_by)


def group_labels_for(route: AMRoute, labels: dict[str, str]) -> dict[str, str]:
    if route.eff_group_by_all:
        return dict(sorted(labels.items()))
    return {name: labels.get(name, "") for name in route.eff_group_by}


def _group_key(route: AMRoute, labels: dict[str, str]) -> tuple[str, dict[str, str]]:
    gl = group_labels_for(route, labels)
    key = ",".join(f"{k}={v}" for k, v in sorted(gl.items())) if gl else "(라벨 없음)"
    return key, gl


def simulate(cfg: AMConfig, alerts: list[AlertItem], silences: list[SilenceItem], now: float) -> list[AlertResult]:
    results: list[AlertResult] = []
    valid = [a for a in alerts if a.error is None]
    for alert in alerts:
        res = AlertResult(alert=alert)
        results.append(res)
        if alert.error is not None or cfg.route is None:
            continue
        matched = match_routes(cfg.route, alert.labels)
        for route in matched:
            key, gl = _group_key(route, alert.labels)
            res.matches.append(RouteMatch(
                route_path=route.path, receiver=route.receiver, group_labels=gl, group_key=key,
                group_wait_s=route.eff_group_wait_s, group_interval_s=route.eff_group_interval_s,
                repeat_interval_s=route.eff_repeat_interval_s, is_root=route.depth == 0))
        for silence in silences:
            if silence.active_at(now) and silence.matches(alert.labels):
                res.silenced_by.append(silence.id or f"silence[{silence.index}]")
        if alert.state == "firing":
            for rule in cfg.inhibit_rules:
                if rule.matchers_error or not rule.source or not rule.target:
                    continue
                if not rule.match_target(alert.labels):
                    continue
                exclude_two_sided = rule.match_source(alert.labels)
                for source in valid:
                    if source.index == alert.index or source.state != "firing":
                        continue
                    if source.labels == alert.labels:
                        continue
                    if not rule.match_source(source.labels):
                        continue
                    if exclude_two_sided and rule.match_target(source.labels):
                        continue
                    if not rule.same_equalities(source.labels, alert.labels):
                        continue
                    if source.index not in res.inhibited_by:
                        res.inhibited_by.append(source.index)
                    if rule.index not in res.inhibited_rules:
                        res.inhibited_rules.append(rule.index)
                    break
    return results
