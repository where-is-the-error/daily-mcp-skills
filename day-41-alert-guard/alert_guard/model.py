"""묶음 — 규칙 파일들 · Alertmanager 설정 · 알림 목록 · 침묵 목록 · 기준(policy)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import alertmanager as AM
from . import ruleset as RS
from .duration import DurationError, parse_duration
from .yamlutil import parse_yaml

RESERVED_BUNDLE_FILES = {"policy.yaml", "policy.yml", "policy.json", "alerts.yaml", "alerts.yml",
                         "alerts.json", "silences.yaml", "silences.yml", "silences.json"}


@dataclass
class Policy:
    scrape_interval_s: float | None = None
    scrape_interval_text: str | None = None
    scrape_interval_error: str | None = None
    evaluation_interval_s: float | None = None
    evaluation_interval_text: str | None = None
    evaluation_interval_error: str | None = None
    now: float | None = None
    now_text: str | None = None
    now_error: str | None = None
    required_labels: list[str] = field(default_factory=list)
    required_annotations: list[str] = field(default_factory=list)
    forbidden_receivers: list[str] = field(default_factory=list)
    max_for_s: float | None = None
    max_for_text: str | None = None
    max_for_error: str | None = None
    severity_min_for: dict[str, float] = field(default_factory=dict)
    severity_min_for_errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "scrape_interval": self.scrape_interval_text or (f"{self.scrape_interval_s}s" if self.scrape_interval_s is not None else None),
            "evaluation_interval": self.evaluation_interval_text or (f"{self.evaluation_interval_s}s" if self.evaluation_interval_s is not None else None),
            "now": self.now, "required_labels": self.required_labels,
            "required_annotations": self.required_annotations,
            "forbidden_receivers": self.forbidden_receivers,
            "max_for": self.max_for_text or (f"{self.max_for_s}s" if self.max_for_s is not None else None),
            "severity_min_for": dict(self.severity_min_for),
        }


@dataclass
class Bundle:
    rule_files: list[RS.RuleFileEntry] = field(default_factory=list)
    alertmanager: AM.AMConfig | None = None
    alerts: list[AM.AlertItem] = field(default_factory=list)
    alerts_error: str | None = None
    has_alerts_input: bool = False
    silences: list[AM.SilenceItem] = field(default_factory=list)
    silences_error: str | None = None
    has_silences_input: bool = False
    policy: Policy = field(default_factory=Policy)
    notes: list[str] = field(default_factory=list)

    def has_anything(self) -> bool:
        return bool(self.rule_files) or self.alertmanager is not None or self.has_alerts_input or self.has_silences_input

    def summary(self) -> str:
        parts: list[str] = []
        if self.rule_files:
            groups = sum(len(f.groups) for f in self.rule_files)
            rules = sum(len(g.rules) for f in self.rule_files for g in f.groups)
            parts.append(f"규칙 파일 {len(self.rule_files)}개 · 그룹 {groups} · 규칙 {rules}")
        else:
            parts.append("규칙 파일 0개")
        if self.alertmanager is not None:
            cfg = self.alertmanager
            if cfg.route is not None:
                routes = sum(1 for _ in cfg.route.walk())
                parts.append(f"Alertmanager: 라우트 {routes} · 수신자 {len(cfg.receivers)} · 억제 {len(cfg.inhibit_rules)} · "
                             f"시간 간격 {len(cfg.time_intervals)}")
            else:
                parts.append(f"Alertmanager: 설정 오류 ({cfg.route_error or cfg.yaml.error or '읽지 못함'})")
        else:
            parts.append("Alertmanager 설정 없음")
        parts.append(f"알림 {len(self.alerts)}개" if self.has_alerts_input else "알림 목록 없음")
        if self.has_silences_input:
            parts.append(f"침묵 {len(self.silences)}개")
        return " · ".join(parts)


def _text(path: Path) -> tuple[str | None, str | None]:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return None, f"읽지 못했다: {exc}"
    try:
        return raw.decode("utf-8"), None
    except UnicodeDecodeError:
        try:
            return raw.decode("utf-8-sig"), None
        except UnicodeDecodeError:
            return None, "UTF-8 로 읽지 못했다"


def add_rules_text(bundle: Bundle, name: str, text: str | None, *, text_error: str | None = None) -> RS.RuleFileEntry:
    entry = RS.load_rules_text(name, text, text_error=text_error)
    if text is not None and entry.yaml.size == 0 and text == "":
        entry.yaml.error = "빈 파일"
    # UTF-8 로 읽지 못한 경우는 yaml 파서가 아니라 text_error 로 들어온다
    bundle.rule_files.append(entry)
    return entry


def add_rules_file(bundle: Bundle, path: Path, name: str | None = None) -> RS.RuleFileEntry:
    text, error = _text(path)
    if error == "UTF-8 로 읽지 못했다":
        entry = RS.load_rules_text(name or path.name, "", text_error=error)
        entry.non_utf8 = error
        bundle.rule_files.append(entry)
        return entry
    return add_rules_text(bundle, name or path.name, text, text_error=error)


def add_alertmanager_text(bundle: Bundle, text: str | None, name: str = "alertmanager.yml", *,
                          text_error: str | None = None) -> AM.AMConfig:
    cfg = AM.load_alertmanager(text, name, text_error=text_error)
    bundle.alertmanager = cfg
    return cfg


def add_alertmanager_file(bundle: Bundle, path: Path) -> AM.AMConfig:
    text, error = _text(path)
    return add_alertmanager_text(bundle, text, path.name, text_error=error)


def _load_data_file(path: Path) -> tuple[object, str | None, dict]:
    text, error = _text(path)
    if error:
        return None, error, {}
    doc = parse_yaml(text)
    if doc.error:
        return None, doc.error, doc.lines
    return doc.data, None, doc.lines


def add_alerts_file(bundle: Bundle, path: Path) -> str | None:
    data, error, lines = _load_data_file(path)
    bundle.has_alerts_input = True
    if error:
        bundle.alerts_error = error
        return error
    alerts, list_error = AM.load_alerts_data(data, lines)
    bundle.alerts = alerts
    bundle.alerts_error = list_error
    return list_error


def add_alerts_text(bundle: Bundle, text: str) -> str | None:
    doc = parse_yaml(text)
    bundle.has_alerts_input = True
    if doc.error:
        bundle.alerts_error = doc.error
        return doc.error
    alerts, list_error = AM.load_alerts_data(doc.data, doc.lines)
    bundle.alerts = alerts
    bundle.alerts_error = list_error
    return list_error


def add_silences_file(bundle: Bundle, path: Path) -> str | None:
    data, error, _ = _load_data_file(path)
    bundle.has_silences_input = True
    if error:
        bundle.silences_error = error
        return error
    silences, list_error = AM.load_silences_data(data)
    bundle.silences = silences
    bundle.silences_error = list_error
    return list_error


def add_silences_text(bundle: Bundle, text: str) -> str | None:
    doc = parse_yaml(text)
    bundle.has_silences_input = True
    if doc.error:
        bundle.silences_error = doc.error
        return doc.error
    silences, list_error = AM.load_silences_data(doc.data)
    bundle.silences = silences
    bundle.silences_error = list_error
    return list_error


def set_policy(bundle: Bundle, *, scrape_interval: str | None = None, evaluation_interval: str | None = None,
               now: float | int | None = None, now_text: str | None = None,
               required_labels: list[str] | None = None, required_annotations: list[str] | None = None,
               forbidden_receivers: list[str] | None = None, max_for: str | None = None,
               severity_min_for: dict[str, str] | None = None, clear: bool = False) -> Policy:
    pol = Policy() if clear else bundle.policy
    if scrape_interval is not None:
        pol.scrape_interval_text = scrape_interval
        pol.scrape_interval_error = None
        try:
            pol.scrape_interval_s = parse_duration(scrape_interval)
        except DurationError as exc:
            pol.scrape_interval_s = None
            pol.scrape_interval_error = str(exc)
    if evaluation_interval is not None:
        pol.evaluation_interval_text = evaluation_interval
        pol.evaluation_interval_error = None
        try:
            pol.evaluation_interval_s = parse_duration(evaluation_interval)
        except DurationError as exc:
            pol.evaluation_interval_s = None
            pol.evaluation_interval_error = str(exc)
    if now is not None:
        pol.now = float(now)
        pol.now_text = now_text or str(now)
        pol.now_error = None
    elif now_text:
        ts, err = AM.parse_rfc3339(now_text)
        pol.now_text = now_text
        if err:
            pol.now_error = err
        else:
            pol.now = ts
            pol.now_error = None
    if required_labels is not None:
        pol.required_labels = [x.strip() for x in required_labels if x.strip()]
    if required_annotations is not None:
        pol.required_annotations = [x.strip() for x in required_annotations if x.strip()]
    if forbidden_receivers is not None:
        pol.forbidden_receivers = [x.strip() for x in forbidden_receivers if x.strip()]
    if max_for is not None:
        pol.max_for_text = max_for
        pol.max_for_error = None
        try:
            pol.max_for_s = parse_duration(max_for)
        except DurationError as exc:
            pol.max_for_s = None
            pol.max_for_error = str(exc)
    if severity_min_for is not None:
        pol.severity_min_for = {}
        pol.severity_min_for_errors = []
        for sev, dur in severity_min_for.items():
            try:
                pol.severity_min_for[sev] = parse_duration(dur)
            except DurationError as exc:
                pol.severity_min_for_errors.append(f"{sev}: {dur!r} — {exc}")
    bundle.policy = pol
    return pol


def classify_bundle_file(path: Path) -> str:
    """묶음 폴더에서 파일 역할 추측 — rules · alertmanager · alerts · silences · policy."""
    lower = path.name.lower()
    if lower in ("alerts.yaml", "alerts.yml", "alerts.json"):
        return "alerts"
    if lower in ("silences.yaml", "silences.yml", "silences.json"):
        return "silences"
    if lower.startswith("alertmanager") and lower.endswith((".yml", ".yaml")):
        return "alertmanager"
    if lower in ("policy.yaml", "policy.yml", "policy.json"):
        return "policy"
    if lower.endswith((".yml", ".yaml", ".json")):
        return "rules"
    return "ignore"


def load_policy_file(bundle: Bundle, path: Path) -> None:
    data, error, _ = _load_data_file(path)
    if error or not isinstance(data, dict):
        bundle.notes.append(f"policy 파일을 읽지 못했다: {error or '매핑이 아니다'}")
        return
    now_value = data.get("now")
    now_ts: float | None = None
    now_text: str | None = None
    if isinstance(now_value, datetime):
        dt = now_value if now_value.tzinfo else now_value.replace(tzinfo=timezone.utc)
        now_ts = dt.timestamp()
    elif isinstance(now_value, (int, float)) and not isinstance(now_value, bool):
        now_ts = float(now_value)
    elif isinstance(now_value, str):
        now_text = now_value
    set_policy(
        bundle,
        scrape_interval=data.get("scrape_interval"),
        evaluation_interval=data.get("evaluation_interval"),
        now=now_ts,
        now_text=now_text,
        required_labels=data.get("required_labels"),
        required_annotations=data.get("required_annotations"),
        forbidden_receivers=data.get("forbidden_receivers"),
        max_for=data.get("max_for"),
        severity_min_for=data.get("severity_min_for"),
    )


def load_bundle_dir(bundle: Bundle, directory: Path) -> None:
    for path in sorted(directory.iterdir()):
        if not path.is_file() or path.name.startswith("."):
            continue
        kind = classify_bundle_file(path)
        if kind == "rules":
            # alertmanager 설정이 규칙 파일로 들어오지 않게: `route:`·`receivers:` 가 있으면 AM
            text, error = _text(path)
            if text and error is None and "\nroute:" in "\n" + text and "receivers:" in text and "groups:" not in text:
                add_alertmanager_text(bundle, text, path.name)
                continue
            add_rules_file(bundle, path)
        elif kind == "alertmanager":
            add_alertmanager_file(bundle, path)
        elif kind == "alerts":
            add_alerts_file(bundle, path)
        elif kind == "silences":
            add_silences_file(bundle, path)
        elif kind == "policy":
            load_policy_file(bundle, path)
