"""규칙 45종 — 걸리는 경우와, 걸리지 **않아야** 하는 경우를 함께 적는다.

각 규칙은 (1) 이 의존성에 적용되지 않으면 None, (2) 적용되고 깨끗하면 "",
(3) 걸리면 이 의존성의 숫자가 들어간 한 문장을 돌려준다.

`fine_when` 은 README 와 `rule_catalog` 가 그대로 보여준다. 예외를 적어 두지 않은 규칙은
조용히 거짓 양성을 만든다 — 그래서 모든 규칙에 예외 문장이 있다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

from . import spdx, typosquat
from .models import (Advisory, Dependency, Manifest, PackageMeta, VersionInfo, days_between)
from .resolve import Resolution
from .versions import parse_requirement, try_parse

BLOCK, WARN, INFO = "block", "warn", "info"

CHAPTER_LICENSE = "라이선스"
CHAPTER_SECURITY = "보안·버전"
CHAPTER_MAINTENANCE = "유지보수"
CHAPTER_SUPPLY = "공급망"
CHAPTER_MANIFEST = "매니페스트"

SEVERITY_LABEL = {BLOCK: "막음", WARN: "주의", INFO: "참고"}


@dataclass(frozen=True)
class Rule:
    id: str
    chapter: str
    severity: str
    title: str
    fine_when: str


@dataclass
class Ctx:
    """규칙 하나가 보는 것. 여기 없는 것은 판정하지 않는다."""

    dep: Dependency
    requirement: object
    resolution: Resolution
    meta: PackageMeta | None
    info: VersionInfo | None
    latest: VersionInfo | None
    policy: spdx.Policy
    today: datetime
    manifest: Manifest | None = None
    project_python: str = ""
    downloads: int = 0

    @property
    def name(self) -> str:
        return self.dep.name

    @property
    def version(self) -> str:
        return self.resolution.resolved or self.dep.spec or "?"

    def age_days(self, published_at: str) -> int | None:
        return days_between(published_at, self.today)


REGISTRY: list[tuple[Rule, Callable[[Ctx], str | None]]] = []


def rule(rule_id: str, chapter: str, severity: str, title: str, fine_when: str):
    def decorate(function: Callable[[Ctx], str | None]) -> Callable[[Ctx], str | None]:
        REGISTRY.append((Rule(rule_id, chapter, severity, title, fine_when), function))
        return function

    return decorate


def all_rules() -> list[Rule]:
    return [item[0] for item in REGISTRY]


def by_id(rule_id: str) -> Rule | None:
    for item in all_rules():
        if item.id == rule_id:
            return item
    return None


# ================================================================ 라이선스

def _license_text(ctx: Ctx) -> str:
    info = ctx.info
    if info is None:
        return ""
    return (info.license or "").strip()


def _depsdev_license(ctx: Ctx) -> str:
    if ctx.info is None:
        return ""
    return " AND ".join(ctx.info.licenses_depsdev)


@rule("license-missing", CHAPTER_LICENSE, BLOCK, "라이선스가 비어 있다",
      "저장소에 LICENSE 파일이 있고 패키지가 이 프로젝트 안에서만 쓰인다면 — 이 도구는 그 파일을 읽지 않는다")
def _license_missing(ctx: Ctx) -> str | None:
    if ctx.meta is None:
        return None
    text = _license_text(ctx)
    if text and text.upper() not in {"UNKNOWN", "NONE", "N/A", "NOASSERTION", "UNLICENSED"}:
        return ""
    if _depsdev_license(ctx):
        return ""
    return f"{ctx.name} {ctx.version} — 레지스트리 라이선스가 비어 있습니다. 조건을 확인할 수 없습니다."


@rule("license-unknown-value", CHAPTER_LICENSE, BLOCK, "라이선스가 '모름'이라고 적혀 있다",
      "deps.dev 가 같은 버전의 라이선스를 알고 있으면 — 그 사실을 먼저 쓴다")
def _license_unknown_value(ctx: Ctx) -> str | None:
    text = _license_text(ctx).upper()
    if not text:
        return None
    if text in {"UNKNOWN", "NONE", "N/A", "NOASSERTION"}:
        return f"{ctx.name} {ctx.version} — 라이선스가 '{_license_text(ctx)}' 입니다. 재배포 조건을 알 수 없습니다."
    if text.startswith("SEE LICENSE IN"):
        return f"{ctx.name} {ctx.version} — 'SEE LICENSE IN' : 약관이 별도 파일에 있어 이 도구는 읽지 못합니다."
    if text in {"UNLICENSED", "PROPRIETARY", "COMMERCIAL"}:
        return f"{ctx.name} {ctx.version} — 독점 라이선스({_license_text(ctx)})로 표시되어 있습니다."
    return ""


@rule("license-network-copyleft", CHAPTER_LICENSE, BLOCK,
      "네트워크 카피레프트(AGPL·SSPL·BUSL)", "서버를 공개하지 않기로 했고 법률 검토를 마쳤다면")
def _license_network(ctx: Ctx) -> str | None:
    text = _license_text(ctx) or _depsdev_license(ctx)
    if not text:
        return None
    verdict = spdx.evaluate(text, ctx.policy)
    families = verdict.families()
    if spdx.NETWORK in families or spdx.SOURCE_AVAILABLE in families:
        return (f"{ctx.name} {ctx.version} — {text} · {spdx.families_text(verdict)}. "
                f"서비스로 제공하면 소스 공개 의무가 붙을 수 있습니다.")
    return ""


@rule("license-proprietary", CHAPTER_LICENSE, BLOCK, "독점 라이선스",
      "사내 전용으로만 쓰고 재배포하지 않는다면")
def _license_proprietary(ctx: Ctx) -> str | None:
    text = _license_text(ctx)
    if not text:
        return None
    verdict = spdx.evaluate(text, ctx.policy)
    if spdx.PROPRIETARY in verdict.families():
        return f"{ctx.name} {ctx.version} — 독점({text}). 재배포·수정 권한을 확인해야 합니다."
    return ""


@rule("license-strong-copyleft", CHAPTER_LICENSE, WARN, "강한 카피레프트(GPL)",
      "GPL 코드를 링크하지 않고 별도 프로세스로만 호출한다면 — 이 도구는 링크 방식을 모른다")
def _license_strong(ctx: Ctx) -> str | None:
    text = _license_text(ctx) or _depsdev_license(ctx)
    if not text:
        return None
    verdict = spdx.evaluate(text, ctx.policy)
    if verdict.status == "ok":
        return ""
    if spdx.STRONG in verdict.families():
        return (f"{ctx.name} {ctx.version} — {text} · {spdx.families_text(verdict)}. "
                f"배포 시 이 프로젝트 소스에도 같은 라이선스가 필요할 수 있습니다.")
    return ""


@rule("license-weak-copyleft", CHAPTER_LICENSE, WARN, "약한 카피레프트(LGPL·MPL·EPL)",
      "수정하지 않고 그대로 가져다 쓰고, 고친 파일만 공개하면 되는 경우")
def _license_weak(ctx: Ctx) -> str | None:
    text = _license_text(ctx) or _depsdev_license(ctx)
    if not text:
        return None
    verdict = spdx.evaluate(text, ctx.policy)
    if verdict.status == "ok":
        return ""
    if spdx.WEAK in verdict.families():
        return f"{ctx.name} {ctx.version} — {text} · {spdx.families_text(verdict)}. 고친 부분의 공개 범위를 확인하세요."
    return ""


@rule("license-outside-policy", CHAPTER_LICENSE, WARN, "정책이 모르는 라이선스",
      "LicenseRef 로 사내에서 이미 검토한 라이선스라면")
def _license_outside_policy(ctx: Ctx) -> str | None:
    text = _license_text(ctx)
    if not text:
        return None
    verdict = spdx.evaluate(text, ctx.policy)
    if spdx.UNKNOWN in verdict.families() and not verdict.error:
        return f"{ctx.name} {ctx.version} — '{text}' 는 정책 목록에 없습니다. 직접 확인해야 합니다."
    return ""


@rule("license-deprecated-id", CHAPTER_LICENSE, INFO, "SPDX 폐기 표기",
      "저장소가 '-only' 와 '-or-later' 를 분명히 적어 두었다면")
def _license_deprecated(ctx: Ctx) -> str | None:
    text = _license_text(ctx)
    if not text:
        return None
    verdict = spdx.evaluate(text, ctx.policy)
    if verdict.deprecated:
        mapped = ", ".join(f"{item} → {spdx.DEPRECATED_IDS[item.upper()]}" for item in verdict.deprecated)
        return f"{ctx.name} {ctx.version} — 폐기된 표기({mapped}). 'only' 인지 'or-later' 인지 흐립니다."
    return ""


@rule("license-expression-complex", CHAPTER_LICENSE, INFO, "AND/OR/WITH 식",
      "한쪽 가지만 골라 쓰고 그 사실을 NOTICE 에 적었다면")
def _license_complex(ctx: Ctx) -> str | None:
    text = _license_text(ctx)
    if not text:
        return None
    verdict = spdx.evaluate(text, ctx.policy)
    if verdict.error:
        return None
    if len(verdict.ids) > 1 or " WITH " in text.upper():
        alternatives = ", ".join(verdict.alternatives) if verdict.alternatives else "없음"
        return (f"{ctx.name} {ctx.version} — '{text}' 는 한 가지가 아닙니다. "
                f"선택 가능: {alternatives or verdict.chosen}.")
    return ""


@rule("license-source-conflict", CHAPTER_LICENSE, WARN, "레지스트리와 deps.dev 의 라이선스가 다르다",
      "한쪽이 자유 텍스트고 다른 쪽이 SPDX 로 정리한 것뿐이라면")
def _license_conflict(ctx: Ctx) -> str | None:
    if ctx.info is None or not ctx.info.licenses_depsdev:
        return None
    text = _license_text(ctx)
    if not text:
        return None
    ours = spdx.evaluate(text, ctx.policy)
    if ours.error:
        return ""
    theirs_raw = " AND ".join(ctx.info.licenses_depsdev)
    theirs = spdx.evaluate(theirs_raw, ctx.policy)
    ours_ids = {item.upper() for item in ours.ids}
    theirs_ids = {item.upper() for item in theirs.ids}
    if ours_ids == theirs_ids:
        return ""
    if not theirs_ids:
        return ""
    return (f"{ctx.name} {ctx.version} — 레지스트리 '{text}' vs deps.dev '{theirs_raw}'. "
            f"같은 버전을 두 출처가 다르게 말합니다.")


@rule("license-classifier-missing", CHAPTER_LICENSE, INFO, "PyPI 분류기에 라이선스 항목이 없다",
      "registry license 필드가 SPDX 로 분명히 적혀 있다면")
def _license_classifier(ctx: Ctx) -> str | None:
    if ctx.dep.ecosystem != "pypi" or ctx.info is None:
        return None
    text = _license_text(ctx)
    if text and spdx.from_free_text(text):
        return ""
    if not text:
        return ""
    return f"{ctx.name} {ctx.version} — PyPI 메타데이터의 라이선스가 자유 텍스트({text!r})입니다. 해석이 갈릴 수 있습니다."


# ================================================================ 보안·버전

@rule("package-not-found", CHAPTER_SECURITY, BLOCK, "레지스트리에서 찾지 못했다",
      "사설 레지스트리에서만 배포하는 패키지라면 — 이 도구는 공개 레지스트리만 본다")
def _package_not_found(ctx: Ctx) -> str | None:
    if ctx.meta is not None:
        return ""
    if ctx.requirement.kind in {"path", "git", "url", "alias"}:
        return ""
    return f"{ctx.name} — 스냅샷이 없습니다. 버전·라이선스·조언을 하나도 확인하지 못했습니다."


@rule("version-yanked", CHAPTER_SECURITY, BLOCK, "yanked·unpublished 버전",
      "yanked 사유가 보안이 아니고, 그 버전이 lockfile 에 이미 박혀 있어 당장 못 옮긴다면")
def _version_yanked(ctx: Ctx) -> str | None:
    if ctx.info is None:
        return None
    if ctx.info.yanked:
        return f"{ctx.name} {ctx.version} — 레지스트리에서 yanked 된 버전입니다. 설치가 실패하거나 경고가 붙습니다."
    return ""


@rule("version-not-in-registry", CHAPTER_SECURITY, BLOCK, "해석된 버전이 레지스트리에 없다",
      "요구사항이 git·URL·로컬 경로라서 버전 비교 자체가 해당되지 않는다면")
def _version_not_found(ctx: Ctx) -> str | None:
    if ctx.meta is None or ctx.resolution.ok:
        return None
    if ctx.requirement.kind in {"git", "url", "path", "alias", "unsupported"}:
        return None
    return f"{ctx.name}@{ctx.dep.spec} — {ctx.resolution.reason}. 이대로면 설치가 실패합니다."


@rule("version-prerelease", CHAPTER_SECURITY, WARN, "사전판(pre-release)을 가리킨다",
      "직접 사전판을 고르려는 것이고 운영 배포가 아니라면")
def _version_prerelease(ctx: Ctx) -> str | None:
    if ctx.info is None or not ctx.info.prerelease:
        return None
    return f"{ctx.name} {ctx.version} — 사전판입니다. API 가 예고 없이 바뀔 수 있습니다."


@rule("version-wildcard", CHAPTER_SECURITY, WARN, "와일드카드·무제한 범위",
      "lockfile 이 있어 설치 버전이 이미 고정되어 있다면")
def _version_wildcard(ctx: Ctx) -> str | None:
    if ctx.requirement.kind == "wildcard":
        return f"{ctx.name}@{ctx.dep.spec} — 상한이 없습니다. 내일 설치하면 다른 코드가 들어옵니다."
    if ctx.requirement.kind == "range":
        operators = {item[0] for item in ctx.requirement.constraints}
        if operators == {">="} or operators == {">"}:
            return f"{ctx.name}@{ctx.dep.spec} — 상한이 없는 범위입니다. major 가 올라가도 따라갑니다."
    return ""


@rule("version-unpinned", CHAPTER_SECURITY, INFO, "정확히 고정하지 않았다",
      "라이브러리를 배포하는 쪽이 범위를 주는 것이 맞다면 — 앱이면 다르다")
def _version_unpinned(ctx: Ctx) -> str | None:
    if ctx.requirement.kind == "exact":
        return ""
    if ctx.requirement.kind in {"git", "url", "path", "alias", "tag", "unsupported", "wildcard"}:
        return None
    if ctx.dep.kind != "runtime":
        return None
    return f"{ctx.name}@{ctx.dep.spec} — 재현 가능한 설치는 lockfile 이 하거나, 정확한 버전이 해야 합니다."


@rule("version-outdated-major", CHAPTER_SECURITY, WARN, "major 두 개 이상 뒤처짐",
      "major 를 올리면 깨지는 API 를 쓰고 있어 일부러 붙잡아 둔 경우")
def _version_outdated(ctx: Ctx) -> str | None:
    gap = ctx.resolution.outdated_major
    if gap is None or gap < 2:
        return None
    return f"{ctx.name} {ctx.version} → 최신 {ctx.resolution.latest} — major {gap}개 차이입니다."


@rule("version-old-release", CHAPTER_SECURITY, INFO, "해석된 버전이 오래됐다",
      "그 버전이 마지막 안정판이고 이후 릴리스가 없다면 — 그 경우는 유지보수 규칙이 잡는다")
def _version_old(ctx: Ctx) -> str | None:
    if ctx.info is None:
        return None
    age = ctx.age_days(ctx.info.published_at)
    if age is None or age < 730:
        return None
    return f"{ctx.name} {ctx.version} — {age // 30}개월 전 배포본입니다."


@rule("advisory-not-checked", CHAPTER_SECURITY, WARN, "이 버전은 OSV 에 물어보지 않았다",
      "OSV 조회를 일부러 끄고(--no-osv) 그 사실을 알고 있다면")
def _advisory_unchecked(ctx: Ctx) -> str | None:
    if ctx.info is None or ctx.info.advisory_checked:
        return None
    return (f"{ctx.name} {ctx.version} — 이 버전의 취약점을 조회하지 않았습니다. "
            f"'없다'가 아니라 '모른다'입니다.")

@rule("advisory-open", CHAPTER_SECURITY, BLOCK, "고칠 버전이 없는 조언",
      "조언이 withdrawn 되었거나 이 프로젝트가 그 기능을 쓰지 않는다면")
def _advisory_open(ctx: Ctx) -> str | None:
    if ctx.info is None or not ctx.info.advisory_checked:
        return None
    open_items = [item for item in ctx.info.advisories if not item.fixed and not item.withdrawn]
    if not open_items:
        return ""
    first = open_items[0]
    return (f"{ctx.name} {ctx.version} — 알려진 취약점 {len(open_items)}건, 고친 버전이 없습니다. "
            f"첫 번째 {first.id} ({first.severity}).")


@rule("advisory-fix-available", CHAPTER_SECURITY, WARN, "고친 버전이 있는 조언",
      "지금 쓰는 버전이 이미 고쳐진 범위 밖이라면 — 그러면 이 규칙은 걸리지 않는다")
def _advisory_fix(ctx: Ctx) -> str | None:
    if ctx.info is None or not ctx.info.advisory_checked:
        return None
    fixed_items = [item for item in ctx.info.advisories if item.fixed and not item.withdrawn]
    if not fixed_items:
        return ""
    from .versions import try_parse as _parse

    current = _parse(ctx.resolution.resolved or "")
    fixed = sorted({item.fixed for item in fixed_items}, key=lambda value: _parse(value) or current)
    ahead = [value for value in fixed if current is None or (_parse(value) or current) > current]
    shown = ahead[:3] or fixed[:3]
    nearest = ahead[0] if ahead else ""
    tail = f"가장 가까운 수정: {nearest}." if nearest else "지금 버전보다 위에 고친 버전이 없습니다."
    return (f"{ctx.name} {ctx.version} — 조언 {len(fixed_items)}건, 고친 버전 {', '.join(shown)}. {tail}")


@rule("advisory-high", CHAPTER_SECURITY, BLOCK, "심각도 높은 조언",
      "해당 CVE 의 영향 범위에 이 프로젝트의 사용 방식이 들어가지 않는다면")
def _advisory_high(ctx: Ctx) -> str | None:
    if ctx.info is None or not ctx.info.advisory_checked:
        return None
    high = [item for item in ctx.info.advisories if not item.withdrawn and item.rank() >= 3]
    if not high:
        return ""
    worst = max(high, key=lambda item: item.rank())
    return f"{ctx.name} {ctx.version} — {worst.severity} {worst.id}. {worst.summary or '요약 없음'}"


@rule("advisory-malware", CHAPTER_SECURITY, BLOCK, "악성코드로 등록된 패키지",
      "없다 — 이 경우는 예외를 두지 않는다")
def _advisory_malware(ctx: Ctx) -> str | None:
    if ctx.info is None or not ctx.info.advisory_checked:
        return None
    bad = [item for item in ctx.info.advisories if item.malware]
    if not bad:
        return ""
    return f"{ctx.name} {ctx.version} — 악성코드 신고 {bad[0].id}. 이 버전을 지우고 저장소를 확인해야 합니다."


@rule("advisory-many", CHAPTER_SECURITY, WARN, "조언이 세 건 이상",
      "같은 원인(CVE 하나)을 여러 데이터베이스가 각자 적은 것뿐이라면 — 이 도구는 중복을 합치지 않는다")
def _advisory_many(ctx: Ctx) -> str | None:
    if ctx.info is None or not ctx.info.advisory_checked or len(ctx.info.advisories) < 3:
        return None
    return f"{ctx.name} {ctx.version} — 조언 {len(ctx.info.advisories)}건이 같은 버전에 걸립니다."


@rule("package-deprecated", CHAPTER_SECURITY, WARN, "npm deprecated 표시",
      "deprecated 메시지가 '이 버전만' 이고 상위 버전은 정상이라면")
def _deprecated_package(ctx: Ctx) -> str | None:
    if ctx.info is None or not ctx.info.deprecated:
        return None
    return f"{ctx.name} {ctx.version} — deprecated: {ctx.info.deprecated[:120]}"


@rule("version-tag", CHAPTER_SECURITY, WARN, "dist-tag 로 설치한다",
      "CI 에서 태그를 의도적으로 따라가고 그 사실을 안다면")
def _version_tag(ctx: Ctx) -> str | None:
    if ctx.requirement.kind != "tag":
        return None
    return f"{ctx.name}@{ctx.dep.spec} — 태그는 언제든 다른 버전을 가리킬 수 있습니다."


# ================================================================ 유지보수

@rule("stale-release", CHAPTER_MAINTENANCE, WARN, "최신 릴리스가 2년 넘게 없다",
      "완성된 도구라 더 고칠 것이 없고, 대체재가 없다면")
def _stale_release(ctx: Ctx) -> str | None:
    if ctx.meta is None or ctx.latest is None:
        return None
    age = ctx.age_days(ctx.latest.published_at)
    if age is None or age < 730:
        return None
    return f"{ctx.name} 최신 {ctx.latest.version} — {age // 365}년 넘게 릴리스가 없습니다."


@rule("single-maintainer", CHAPTER_MAINTENANCE, INFO, "관리자가 한 명",
      "그 한 명이 조직 계정이고 2단계 인증이 걸려 있다면 — 이 도구는 그건 모른다")
def _single_maintainer(ctx: Ctx) -> str | None:
    if ctx.dep.ecosystem != "npm" or ctx.info is None or not ctx.info.maintainers:
        return None
    if ctx.info.maintainers > 1:
        return ""
    return f"{ctx.name} — 관리자 {ctx.info.maintainers}명. 계정 탈취가 그대로 배포로 이어집니다."


@rule("many-dependencies", CHAPTER_MAINTENANCE, WARN, "직접 의존성이 30개를 넘는다",
      "그 패키지가 개발 도구 모음이고 배포물에 들어가지 않는다면")
def _many_dependencies(ctx: Ctx) -> str | None:
    if ctx.info is None or not ctx.info.dependencies:
        return None
    if ctx.info.dependencies <= 30:
        return ""
    return f"{ctx.name} {ctx.version} — 직접 의존성 {ctx.info.dependencies}개가 따라옵니다."


@rule("no-repository", CHAPTER_MAINTENANCE, INFO, "저장소 주소가 없다",
      "저장소가 레지스트리 밖에 있고 홈페이지에 적혀 있다면")
def _no_repository(ctx: Ctx) -> str | None:
    if ctx.meta is None:
        return None
    if ctx.meta.repository:
        return ""
    return f"{ctx.name} — 저장소 주소가 메타데이터에 없습니다. 코드를 읽을 곳을 찾기 어렵습니다."


@rule("repository-insecure", CHAPTER_MAINTENANCE, INFO, "저장소가 http",
      "같은 주소의 https 가 없어서 어쩔 수 없다면")
def _repo_insecure(ctx: Ctx) -> str | None:
    if ctx.meta is None:
        return None
    url = (ctx.meta.repository or "").lower()
    if url.startswith("http://"):
        return f"{ctx.name} — 저장소가 http:// 입니다. 코드를 받는 경로가 암호화되지 않습니다."
    return ""


@rule("requires-python-mismatch", CHAPTER_MAINTENANCE, WARN, "이 프로젝트의 파이썬 버전을 지원하지 않는다",
      "그 패키지가 이 프로젝트의 실행 경로에 들어가지 않는다면")
def _requires_python(ctx: Ctx) -> str | None:
    if ctx.dep.ecosystem != "pypi" or ctx.info is None:
        return None
    spec = ctx.info.requires_python.strip()
    project = ctx.project_python.strip()
    if not spec or not project:
        return None
    requirement = parse_requirement(spec, "pypi")
    version = try_parse(project)
    if version is None or requirement.kind not in {"exact", "range"}:
        return None
    from .versions import satisfies

    if satisfies(version, requirement):
        return ""
    return f"{ctx.name} {ctx.version} — requires-python '{spec}' 인데 이 프로젝트는 {project} 입니다."


@rule("size-large", CHAPTER_MAINTENANCE, INFO, "패키지가 5MiB 를 넘는다",
      "빌드 도구라서 배포물에 들어가지 않는다면")
def _size_large(ctx: Ctx) -> str | None:
    if ctx.info is None or not ctx.info.unpacked_size:
        return None
    if ctx.info.unpacked_size <= 5 * 1024 * 1024:
        return ""
    return f"{ctx.name} {ctx.version} — 압축을 푼 크기 {ctx.info.unpacked_size / 1048576:.1f}MiB."


@rule("low-adoption", CHAPTER_MAINTENANCE, INFO, "최근 한 달 다운로드가 1,000 미만",
      "사내 패키지거나 방금 공개한 패키지라면 — 숫자는 인기의 근거일 뿐 안전의 근거가 아니다")
def _low_adoption(ctx: Ctx) -> str | None:
    if ctx.dep.ecosystem != "npm" or not ctx.downloads:
        return None
    if ctx.downloads >= 1000:
        return ""
    return f"{ctx.name} — 지난달 다운로드 {ctx.downloads:,}회. 쓰는 사람이 적으면 문제도 늦게 발견됩니다."


# ================================================================ 공급망

@rule("typosquat-near-popular", CHAPTER_SUPPLY, BLOCK, "인기 패키지와 이름이 비슷하다",
      "이름이 우연히 비슷하고 저장소·관리자를 직접 확인했다면")
def _typosquat(ctx: Ctx) -> str | None:
    found = typosquat.suspects(ctx.name, ctx.dep.ecosystem)
    if not found:
        return ""
    parts = ", ".join(f"{name}({reason})" for name, reason in found)
    return f"{ctx.name} — 인기 패키지와 이름이 비슷합니다: {parts}. 설치 전에 저장소를 직접 확인하세요."


@rule("scope-confusion", CHAPTER_SUPPLY, WARN, "스코프가 붙은 이름이 인기 이름과 같다",
      "@types/ 스코프(DefinitelyTyped)이거나, 그 스코프가 이 조직의 공식 스코프라면")
def _scope_confusion(ctx: Ctx) -> str | None:
    bare = typosquat.scope_confusion(ctx.name, ctx.dep.ecosystem)
    if not bare:
        return None
    return f"{ctx.name} — 스코프만 다르고 이름은 인기 패키지 '{bare}' 와 같습니다. 어느 조직의 스코프인지 확인하세요."


@rule("install-script", CHAPTER_SUPPLY, WARN, "설치할 때 스크립트가 돈다",
      "그 스크립트가 저장소에 공개되어 있고 읽어 보았다면")
def _install_script(ctx: Ctx) -> str | None:
    if ctx.info is None or not ctx.info.install_scripts:
        return None
    hooks = ", ".join(sorted(ctx.info.install_scripts))
    return f"{ctx.name} {ctx.version} — 설치 시 실행되는 훅 {hooks}. 코드를 실행하기 전에 읽을 수 있어야 합니다."


@rule("install-script-network", CHAPTER_SUPPLY, BLOCK, "설치 스크립트가 네트워크에서 받아온다",
      "사내 미러에서만 받도록 고정했고 그 주소를 확인했다면")
def _install_network(ctx: Ctx) -> str | None:
    if ctx.info is None or not ctx.info.install_scripts:
        return None
    risky = []
    for hook, body in ctx.info.install_scripts.items():
        lowered = body.lower()
        if any(marker in lowered for marker in ("curl ", "wget ", "http://", "https://", "eval", "base64", "node -e")):
            risky.append(hook)
    if not risky:
        return ""
    return f"{ctx.name} {ctx.version} — 설치 훅 {', '.join(risky)} 이 네트워크·동적 실행을 씁니다."


@rule("git-dependency", CHAPTER_SUPPLY, WARN, "git 참조로 설치한다",
      "특정 커밋 SHA 로 고정했다면 — 그러면 재현은 되지만 리뷰는 여전히 필요하다")
def _git_dependency(ctx: Ctx) -> str | None:
    if ctx.requirement.kind != "git":
        return None
    return f"{ctx.name} — git 참조({ctx.dep.spec[:80]}). 태그·브랜치는 나중에 다른 코드를 가리킵니다."


@rule("url-dependency", CHAPTER_SUPPLY, WARN, "URL 타르볼로 설치한다",
      "해시를 함께 적어 두었다면")
def _url_dependency(ctx: Ctx) -> str | None:
    if ctx.requirement.kind != "url":
        return None
    return f"{ctx.name} — URL 에서 직접 받습니다({ctx.dep.spec[:80]}). 그 URL 의 내용이 바뀌면 설치도 바뀝니다."


@rule("path-dependency", CHAPTER_SUPPLY, WARN, "로컬 경로를 가리킨다",
      "같은 저장소의 워크스페이스 패키지라면")
def _path_dependency(ctx: Ctx) -> str | None:
    if ctx.requirement.kind != "path":
        return None
    return f"{ctx.name} — 로컬 경로({ctx.dep.spec[:60]}). 다른 사람의 기계에서는 설치되지 않습니다."


@rule("alias-dependency", CHAPTER_SUPPLY, WARN, "다른 패키지의 별칭으로 설치한다",
      "이름을 바꿔 끼우는 것이 의도된 마이그레이션이라면")
def _alias_dependency(ctx: Ctx) -> str | None:
    if ctx.requirement.kind != "alias":
        return None
    return f"{ctx.name} — 실제로는 {ctx.requirement.target} 를 설치합니다. 이름과 코드가 다릅니다."


@rule("duplicate-dependency", CHAPTER_MANIFEST, WARN, "같은 패키지가 두 묶음에 있다",
      "runtime 과 dev 에 같은 범위로 적혀 있어 실제로 한 번만 설치된다면")
def _duplicate(ctx: Ctx) -> str | None:
    if ctx.manifest is None:
        return None
    from .manifest import duplicate_groups

    from .models import canonical_name

    key = canonical_name(ctx.name, ctx.dep.ecosystem)
    groups = duplicate_groups(ctx.manifest).get(key) or []
    if len(groups) < 2:
        return ""
    specs = {item.spec for item in groups}
    kinds = ", ".join(f"{item.kind}:{item.spec}" for item in groups)
    if len(specs) == 1:
        return ""
    return f"{ctx.name} — 같은 패키지를 여러 묶음에 다른 범위로 적었습니다({kinds}). 하나만 남기세요."


@rule("unparsed-requirement", CHAPTER_MANIFEST, INFO, "요구사항을 해석하지 못했다",
      "그 표기가 이 생태계의 정식 문법이라면 — 이 도구의 파서가 좁을 수 있다")
def _unparsed(ctx: Ctx) -> str | None:
    if ctx.requirement.kind != "unsupported":
        return None
    return f"{ctx.name}@{ctx.dep.spec} — 범위를 읽지 못했습니다({ctx.requirement.note or '형식'})."


@rule("missing-lockfile", CHAPTER_MANIFEST, INFO, "lockfile 이 없다",
      "라이브러리를 배포하는 저장소라 lockfile 을 일부러 두지 않는다면")
def _missing_lockfile(ctx: Ctx) -> str | None:
    if ctx.manifest is None or ctx.manifest.has_lockfile:
        return None
    if ctx.dep.kind != "runtime":
        return None
    return f"{ctx.name} — lockfile 이 없어 실제로 설치될 하위 의존성은 이 도구가 세지 못합니다."
