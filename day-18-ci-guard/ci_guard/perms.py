"""GITHUB_TOKEN 의 권한 — 무엇을 줄 수 있고, 무엇이 조용히 무시되는가.

GitHub 이 아는 스코프는 정해져 있다. 여기 없는 이름은 오류가 아니라 '무시'다.
값도 read·write·none 셋뿐이다. 그래서 이 파일은 '아는 이름'과 '아는 값'을 들고 있다.
"""

from __future__ import annotations

from typing import Any

SCOPES = {
    "actions", "attestations", "checks", "contents", "deployments",
    "discussions", "id-token", "issues", "models", "packages", "pages",
    "pull-requests", "repository-projects", "security-events", "statuses",
}

VALUES = {"read", "write", "none"}


def unknown_scopes(permissions: dict[str, Any]) -> list[str]:
    return [str(scope) for scope in permissions if str(scope) not in SCOPES]


def invalid_values(permissions: dict[str, Any]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for scope, value in permissions.items():
        if str(scope) not in SCOPES:
            continue
        text = str(value).strip()
        if "${{" in text:
            continue
        if text not in VALUES:
            out.append((str(scope), text))
    return out


def has_write(permissions: Any, scope: str) -> bool:
    if isinstance(permissions, dict):
        return str(permissions.get(scope, "")) == "write"
    if isinstance(permissions, str) and permissions.strip() == "write-all":
        return True
    return False


def normalize(permissions: Any) -> dict[str, str]:
    """워크플로 수준 권한을 사전으로. write-all·read-all 은 펴지 않고 표시만 한다."""
    if isinstance(permissions, dict):
        return {str(k): str(v) for k, v in permissions.items()}
    return {}


def describe(permissions: Any) -> str:
    if permissions is None:
        return "없음 (저장소 기본값)"
    if isinstance(permissions, str):
        return permissions.strip() or "빈 값"
    if isinstance(permissions, dict):
        if not permissions:
            return "없음 (모든 스코프 none)"
        return ", ".join(f"{k}: {v}" for k, v in permissions.items())
    return str(permissions)
