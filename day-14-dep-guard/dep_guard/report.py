"""사람이 읽는 출력 — 판정과 근거 숫자를 같은 줄에 둔다."""

from __future__ import annotations

from . import spdx
from .audit import AuditResult, DepReport, UpgradeStep
from .models import PackageMeta
from .rules import SEVERITY_LABEL, all_rules

LIMITS = """\
한계 — 이 도구가 판정하지 않는 것
· 실제 코드: 설치 스크립트 본문·난독화·전송 코드를 실행하거나 읽지 않는다.
· 하위 의존성: lockfile 을 읽지 않으므로, 따라오는 패키지의 수·취약점은 세지 않는다.
· 법률: 라이선스 '계열'만 나눈다. 링크 방식·배포 형태에 따른 최종 판단은 사람과 변호사의 몫이다.
· 사설 레지스트리·프라이빗 패키지: 공개 레지스트리 스냅샷만 본다.
· OSV 에 아직 등록되지 않은 취약점은 알 수 없다. 스냅샷을 받은 시각 이후의 변경도 모른다.
"""


def header(result: AuditResult) -> list[str]:
    manifest = result.manifest
    kinds = manifest.by_kind()
    kind_text = " · ".join(f"{key} {value}" for key, value in sorted(kinds.items())) or "의존성 없음"
    return [
        f"매니페스트: {manifest.path or '(inline)'} · {manifest.ecosystem} · {kind_text}",
        f"스냅샷이 있는 패키지 {len(result.reports) - len(result.missing)}/{len(result.reports)}"
        + (f" · 없는 패키지: {', '.join(result.missing)}" if result.missing else ""),
    ]


def counts(result: AuditResult) -> str:
    return (f"막음 {result.count('block')} · 주의 {result.count('warn')} · "
            f"참고 {result.count('info')}")


def summary_lines(result: AuditResult) -> list[str]:
    manifest = result.manifest
    lines = [
        f"규칙 통과율 {result.score}/100 · 판정 {result.verdict} · {counts(result)}",
        f"의존성 {len(manifest.deps)}개 · 판정한 규칙 {sum(report.evaluated for report in result.reports)}회",
    ]
    blocking = result.blocking()
    if blocking:
        lines.append("")
        lines.append("설치 전에 고칠 것")
        for item in blocking:
            lines.append("  · " + item.message)
    return lines


def dep_lines(report: DepReport, show_all: bool = True) -> list[str]:
    dep = report.dep
    resolved = report.resolution.resolved or dep.spec or "?"
    head = f"{dep.name}@{dep.spec} → {resolved} · 통과율 {report.score}/100 · {report.verdict}"
    if report.resolution.latest and report.resolution.latest != resolved:
        head += f" (최신 {report.resolution.latest})"
    lines = [head]
    if not report.findings:
        lines.append("  걸린 규칙 없음")
        return lines
    order = {"block": 0, "warn": 1, "info": 2}
    for item in sorted(report.findings, key=lambda finding: order.get(finding.severity, 3)):
        if not show_all and item.severity == "info":
            continue
        lines.append(f"  [{SEVERITY_LABEL[item.severity]}] {item.rule} — {item.message}")
    return lines


def audit_text(result: AuditResult, show_all: bool = True) -> str:
    lines = header(result) + [""] + summary_lines(result) + [""]
    for report in result.reports:
        lines.extend(dep_lines(report, show_all))
        lines.append("")
    lines.append(LIMITS)
    if result.checked_at:
        lines.append(f"검사 시각: {result.checked_at}")
    return "\n".join(lines).rstrip()


def package_lines(meta: PackageMeta, show_versions: int = 5) -> list[str]:
    lines = [
        f"{meta.ecosystem}:{meta.name} — 버전 {len(meta.versions)}개 · 최신 {meta.latest or '?'}"
        + (f" · 지난달 다운로드 {meta.downloads_last_month:,}" if meta.downloads_last_month else ""),
        f"출처: {', '.join(meta.sources) or '없음'} · 받은 시각 {meta.fetched_at or '?'}",
        f"저장소: {meta.repository or '(없음)'}",
    ]
    if meta.notes:
        lines.extend("  · " + note for note in meta.notes)
    tail = meta.versions[-show_versions:]
    for info in tail:
        flags = []
        if info.deprecated:
            flags.append("deprecated")
        if info.yanked:
            flags.append("yanked")
        if info.prerelease:
            flags.append("사전판")
        if info.advisories:
            flags.append(f"조언 {len(info.advisories)}")
        if info.install_scripts:
            flags.append("설치 훅 " + ",".join(sorted(info.install_scripts)))
        lines.append(f"  {info.version:<14} {info.published_at[:10]:<12} {info.license or '?':<18} "
                     f"{' · '.join(flags)}")
    return lines


def upgrade_lines(meta: PackageMeta, current: str, same: list[UpgradeStep],
                  major: list[UpgradeStep], hints: list[tuple[str, bool]] | None = None) -> list[str]:
    lines = [f"{meta.name} {current} → 안전한 다음 버전"]
    if hints:
        lines.append("  조언이 직접 말하는 수정 버전")
        for version, present in hints[:5]:
            mark = "스냅샷에 있음" if present else "스냅샷에 없음 — fetch 로 받아야 확인"
            lines.append(f"    {version}  ({mark})")
    if not same and not major:
        lines.append("  같은 major 안에 조언·라이선스·deprecation 을 모두 피하는 버전이 없습니다.")
        lines.append("  다음 선택: major 를 올리거나, 패키지를 바꾸거나, 위험을 문서로 남기고 유지.")
        return lines
    if same:
        lines.append("  같은 major (덜 깨진다)")
        for step in same:
            extra = f" · {', '.join(step.notes)}" if step.notes else ""
            lines.append(f"    {step.version}  ({step.published_at[:10]}){extra}")
    if major:
        lines.append("  major 를 넘는 안전 버전 (API 가 바뀔 수 있다)")
        for step in major:
            extra = f" · {', '.join(step.notes)}" if step.notes else ""
            lines.append(f"    {step.version}  ({step.published_at[:10]}){extra}")
    return lines


def license_lines(meta: PackageMeta, policy: spdx.Policy) -> list[str]:
    lines = [f"{meta.ecosystem}:{meta.name} — 라이선스 정책({policy.project_license} 프로젝트)"]
    seen: set[str] = set()
    for info in reversed(meta.versions):
        text = info.license or " AND ".join(info.licenses_depsdev)
        if not text or text in seen:
            continue
        seen.add(text)
        verdict = spdx.evaluate(text, policy)
        label = {"ok": "허용", "warn": "확인", "block": "막음"}.get(verdict.status, "?")
        lines.append(f"  {info.version:<14} {label:<4} {text} — {spdx.families_text(verdict)}")
    if not seen:
        lines.append("  라이선스 정보가 없습니다 — 확인할 수 없습니다.")
    return lines


def rule_lines() -> list[str]:
    lines = [f"규칙 {len(all_rules())}종"]
    for rule in all_rules():
        lines.append(f"  {rule.id:<28} {SEVERITY_LABEL[rule.severity]:<3} {rule.chapter:<6} {rule.title}")
        lines.append(f"      문제 아닌 때: {rule.fine_when}")
    return lines


def coverage_lines(store) -> list[str]:
    stats = store.stats()
    return [f"스냅샷: npm {stats['npm']}개 · PyPI {stats['pypi']}개 · 폴더 {store.root}"]
