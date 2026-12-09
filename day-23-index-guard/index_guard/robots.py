"""robots.txt — '허락'을 계산한다. 읽는 척하지 않는다.

규칙은 RFC 9309 와 Google 문서를 따른다.
· 그룹은 `User-agent` 줄로 시작하고, 규칙(`Allow`·`Disallow`)이 붙는다.
· 크롤러에게 적용되는 그룹은 **가장 길게 일치하는 제품 토큰** 하나다(`*` 는 모두).
· 경로는 prefix 일치, `*` 는 임의 문자열, `$` 는 끝 고정.
· 가장 긴 패턴이 이긴다. 길이가 같으면 `Allow` 가 이긴다.
· `Disallow:` (빈 값)은 '전부 허용'이다 — 아무것도 막지 않는다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

GOOGLEBOT = "Googlebot"


@dataclass
class Rule:
    allow: bool
    pattern: str
    line: int

    @property
    def length(self) -> int:
        return len(self.pattern)


@dataclass
class Group:
    agents: list[str] = field(default_factory=list)
    rules: list[Rule] = field(default_factory=list)
    crawl_delay: str | None = None
    line: int = 0


@dataclass
class Decision:
    allowed: bool
    pattern: str | None
    line: int | None
    agent: str | None
    reason: str

    def __str__(self) -> str:
        if self.pattern is None:
            return f"허용 — {self.reason}"
        verb = "허용" if self.allowed else "차단"
        return f"{verb} — `{self.pattern}` ({self.agent} · {self.line}번째 줄) · {self.reason}"


def _pattern_regex(pattern: str) -> re.Pattern[str]:
    anchored = pattern.endswith("$")
    body = pattern[:-1] if anchored else pattern
    parts = [re.escape(piece) for piece in body.split("*")]
    expr = ".*".join(parts)
    return re.compile(expr + ("$" if anchored else ""), re.DOTALL)


def _strip_comment(line: str) -> str:
    index = line.find("#")
    return line if index < 0 else line[:index]


class Robots:
    """파싱 결과와 판정. `text=None` 은 '파일이 없다'(404)는 뜻으로 전부 허용이다."""

    def __init__(self, text: str | None = None, status: int = 200) -> None:
        self.text = text
        self.status = status
        self.groups: list[Group] = []
        self.sitemaps: list[str] = []
        self.unknown_directives: list[tuple[str, int]] = []
        self.empty_rules: list[tuple[str, int]] = []
        if text:
            self._parse(text)

    # ---------------------------------------------------------- 파싱
    def _parse(self, text: str) -> None:
        current: Group | None = None
        seen_rule = False
        for number, raw in enumerate(text.splitlines(), start=1):
            line = _strip_comment(raw).strip()
            if not line or ":" not in line:
                continue
            key, _, value = line.partition(":")
            key = key.strip().lower()
            value = value.strip()
            if key == "user-agent":
                if current is None or seen_rule:
                    current = Group(line=number)
                    self.groups.append(current)
                    seen_rule = False
                current.agents.append(value.lower())
            elif key in ("allow", "disallow"):
                if current is None or not current.agents:
                    # User-agent 앞에 온 규칙은 어느 그룹에도 속하지 않는다(RFC 9309) — 무시한다.
                    continue
                if value:
                    current.rules.append(Rule(allow=key == "allow", pattern=value, line=number))
                else:
                    self.empty_rules.append((key, number))
                seen_rule = True
            elif key == "crawl-delay":
                if current is None or not current.agents:
                    continue
                current.crawl_delay = value
                seen_rule = True
            elif key == "sitemap":
                if value:
                    self.sitemaps.append(value)
            else:
                self.unknown_directives.append((key, number))

    # ---------------------------------------------------------- 그룹 고르기
    def group_for(self, user_agent: str) -> Group | None:
        ua = (user_agent or GOOGLEBOT).lower()
        best: Group | None = None
        best_len = -1
        for group in self.groups:
            length = -1
            for agent in group.agents:
                if agent == "*":
                    length = max(length, 0)
                elif ua.startswith(agent):
                    length = max(length, len(agent))
            if length > best_len:
                best, best_len = group, length
        return best

    def _merged_rules(self, user_agent: str) -> tuple[list[Rule], str | None]:
        """같은 토큰의 그룹이 여럿이면 규칙을 합친다(RFC 9309)."""
        ua = (user_agent or GOOGLEBOT).lower()
        chosen: list[Group] = []
        best_len = -1
        for group in self.groups:
            length = -1
            for agent in group.agents:
                if agent == "*":
                    length = max(length, 0)
                elif ua.startswith(agent):
                    length = max(length, len(agent))
            if length < 0:
                continue
            if length > best_len:
                best_len = length
                chosen = [group]
            elif length == best_len and best_len > 0:
                chosen.append(group)
        if not chosen:
            return [], None
        rules: list[Rule] = []
        for group in chosen:
            rules.extend(group.rules)
        agent = chosen[0].agents[0] if chosen else None
        return rules, agent

    # ---------------------------------------------------------- 판정
    def check(self, url_or_path: str, user_agent: str = GOOGLEBOT) -> Decision:
        from urllib.parse import urlsplit

        parts = urlsplit(url_or_path)
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        if not self.text:
            return Decision(True, None, None, None,
                            "robots.txt 가 없습니다(404) — 전부 허용" if self.status == 404 else "규칙 없음")
        rules, agent = self._merged_rules(user_agent)
        if not rules:
            return Decision(True, None, None, agent, f"{user_agent} 에 적용되는 규칙이 없습니다")
        best: Rule | None = None
        for rule in rules:
            if not _pattern_regex(rule.pattern).match(path):
                continue
            if best is None or rule.length > best.length or (rule.length == best.length and rule.allow):
                best = rule
        if best is None:
            return Decision(True, None, None, agent, "어떤 규칙도 이 경로에 맞지 않습니다")
        return Decision(best.allow, best.pattern, best.line, agent,
                        f"가장 긴 일치 패턴 {best.length}자")

    def allowed(self, url_or_path: str, user_agent: str = GOOGLEBOT) -> bool:
        return self.check(url_or_path, user_agent).allowed

    # ---------------------------------------------------------- 조회
    def agents(self) -> list[str]:
        return [agent for group in self.groups for agent in group.agents]

    def rule_count(self) -> int:
        return sum(len(group.rules) for group in self.groups)

    def to_dict(self) -> dict:
        return {
            "groups": [{"agents": g.agents, "rules": len(g.rules), "crawlDelay": g.crawl_delay}
                       for g in self.groups],
            "sitemaps": self.sitemaps,
            "rules": self.rule_count(),
        }


def load_robots(root: str | None, text: str | None = None) -> Robots | None:
    """폴더의 robots.txt 를 읽는다. 없으면 None(규칙 없음)."""
    from pathlib import Path

    if text is not None:
        return Robots(text)
    if not root:
        return None
    path = Path(root) / "robots.txt"
    if not path.is_file():
        return Robots(None, status=404)
    return Robots(path.read_text(encoding="utf-8", errors="replace"))
