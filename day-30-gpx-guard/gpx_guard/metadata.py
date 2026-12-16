"""작성 정보와 생체·기기 — 좌표 밖에서 사람을 가리키는 것들.

좌표를 다 지워도 남는 것이 있다. `creator`(앱), `metadata/author`(계정 이름·이메일),
심박·파워, 기기 일련번호. 이 값들은 '위치'보다 사람에 가깝다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import rules
from .model import Finding, GpxFile

APP_NAMES = (
    "strava", "garmin", "wahoo", "osmand", "komoot", "apple", "samsung", "coros",
    "suunto", "polar", "bryton", "lezyne", "ridewithgps", "google", "gpsbabel",
    "adidas", "nike", "runtastic", "locus", "oruxmaps", "geotracker", "zeopoxa",
    "wikiloc", "mapmyrun", "endomondo", "runtastic", "gpxsee", "qgis", "gpx.studio",
    "brouter", "organic maps", "outdooractive", "alltrails", "gaia", "calimoto",
)
SERIAL_KEYS = ("serial", "serialnumber", "device", "deviceid", "devicename", "unitid")
USER_KEYS = ("userid", "user", "account", "accountid", "athleteid", "memberid")
HR_KEYS = ("hr", "heartrate", "heart_rate")
POWER_KEYS = ("power", "watts", "watt")
CAD_KEYS = ("cad", "cadence")
TEMP_KEYS = ("atemp", "temp", "temperature", "airtemp")
CLEANED_CREATOR = "gpx-guard"

_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)


@dataclass
class MetadataReport:
    creator: str = ""
    app: str = ""
    extensions: dict[str, int] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"creator": self.creator or None, "app": self.app or None,
                "extensions": self.extensions}


def _leaf(key: str) -> str:
    return key.rsplit("/", 1)[-1].lower()


def app_name(creator: str) -> str:
    text = (creator or "").lower()
    for name in APP_NAMES:
        if name in text:
            return name
    return ""


def _masked(value: str, keep: int = 1) -> str:
    if not value:
        return ""
    text = value.strip()
    if "@" in text:
        head, _, domain = text.partition("@")
        return f"{head[:keep]}***@{domain[:1]}***"
    return text[:keep] + "***" if len(text) > keep else "***"


def analyze(gpx: GpxFile) -> MetadataReport:
    subject = gpx.name
    report = MetadataReport(creator=gpx.creator, app=app_name(gpx.creator))
    meta = gpx.metadata

    if gpx.creator and gpx.creator.strip().lower() != CLEANED_CREATOR:
        app = report.app
        report.findings.append(rules.finding(
            "meta-creator-app", subject,
            f"creator = '{gpx.creator}'" + (f" ({app} 앱)" if app else ""),
            evidence="이 파일을 만든 앱·기기가 그대로 적혀 있다"))
    if meta.get("author_name"):
        report.findings.append(rules.finding(
            "meta-author-name", subject, "작성자 이름이 있다",
            evidence=f"metadata/author/name: {_masked(meta['author_name'], 1)}"))
    if meta.get("author_email"):
        report.findings.append(rules.finding(
            "meta-author-email", subject, "작성자 이메일이 있다",
            evidence=f"metadata/author/email: {_masked(meta['author_email'])}"))
    if meta.get("author_link"):
        report.findings.append(rules.finding(
            "meta-author-link", subject, "작성자 프로필 링크가 있다",
            evidence=_masked(meta["author_link"], 12)))
    if meta.get("name"):
        report.findings.append(rules.finding(
            "meta-track-name", subject, f"metadata 이름: {_masked(meta['name'], 2)}",
            evidence="metadata/name"))
    if meta.get("desc"):
        report.findings.append(rules.finding(
            "meta-desc", subject, "metadata 설명이 있다",
            evidence=f"metadata/desc: {_masked(meta['desc'], 2)}"))
    for key, rule_id in (("keywords", "meta-keywords"), ("copyright", "meta-copyright")):
        if meta.get(key):
            report.findings.append(rules.finding(
                rule_id, subject, f"metadata/{key} 가 있다",
                evidence=_masked(meta[key], 4)))
    if meta.get("link") or meta.get("url"):
        report.findings.append(rules.finding(
            "meta-link", subject, "metadata 가 바깥 링크를 가리킨다",
            evidence=_masked(meta.get("link") or meta.get("url"), 12)))

    named = [track for track in gpx.tracks if track.name]
    if named:
        report.findings.append(rules.finding(
            "meta-track-name", subject,
            f"트랙 이름이 {len(named)}개 있다 (예: {_masked(named[0].name, 2)})",
            evidence="trk/name"))
    described = [track for track in gpx.tracks if track.desc]
    if described:
        report.findings.append(rules.finding(
            "meta-desc", subject, f"트랙 설명이 {len(described)}개 있다",
            evidence=f"trk/desc: {_masked(described[0].desc, 2)}"))
    for track in gpx.tracks:
        if track.src:
            report.findings.append(rules.finding(
                "meta-creator-app", subject, f"trk/src = '{track.src}'",
                evidence="어느 앱·기기에서 왔는지 적혀 있다"))

    report.extensions = gpx.point_extensions()
    extended = dict(gpx.extensions)
    for track in gpx.tracks:
        extended.update(track.extensions)
    for key, value in extended.items():
        report.extensions.setdefault(f"gpx/{key}" if key in gpx.extensions else f"trk/{key}", 1)
        if value and _ID.match(value.strip()):
            report.extensions.setdefault("uuid", 1)
    if report.extensions:
        top = sorted(report.extensions.items(), key=lambda item: -item[1])[:6]
        report.findings.append(rules.finding(
            "sens-extensions", subject,
            f"확장 데이터 {len(report.extensions)}종",
            evidence=", ".join(f"{name}×{count}" for name, count in top)))

    leaves = {_leaf(key): key for key in list(report.extensions) + list(extended)}
    if any(any(name in leaf for name in HR_KEYS) for leaf in leaves):
        report.findings.append(rules.finding(
            "sens-heart-rate", subject, "심박 데이터가 들어 있다",
            evidence="확장 트랙포인트에 hr 값"))
    if any(any(name in leaf for name in POWER_KEYS) for leaf in leaves):
        report.findings.append(rules.finding(
            "sens-power", subject, "파워 데이터가 들어 있다", evidence="watts 값"))
    if any(any(name in leaf for name in CAD_KEYS) for leaf in leaves):
        report.findings.append(rules.finding(
            "sens-cadence", subject, "케이던스 데이터가 들어 있다", evidence="cad 값"))
    if any(any(name in leaf for name in TEMP_KEYS) for leaf in leaves):
        report.findings.append(rules.finding(
            "sens-temperature", subject, "온도 데이터가 들어 있다", evidence="atemp·temp 값"))

    serials = [(key, value) for key, value in extended.items()
               if any(name == _leaf(key) for name in SERIAL_KEYS)]
    if serials:
        key, value = serials[0]
        report.findings.append(rules.finding(
            "sens-serial", subject, "기기 일련번호로 보이는 값이 있다",
            evidence=f"{key}: {_masked(value, 3)}"))
    users = [(key, value) for key, value in list(extended.items()) + list(gpx.metadata.items())
             if any(name == _leaf(key) for name in USER_KEYS)]
    if users:
        key, value = users[0]
        report.findings.append(rules.finding(
            "sens-user-id", subject, "사용자 ID 로 보이는 값이 있다",
            evidence=f"{key}: {_masked(str(value), 2)}"))
    return report
