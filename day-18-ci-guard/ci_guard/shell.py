"""`run:` 안의 셸 — 표현식이 어디에 박히는지, 그 자리가 안전한지.

GitHub Actions 는 `run:` 을 셸에 넘기기 **전에** `${{ }}` 를 글자로 바꿔 넣는다.
그래서 `run: echo "${{ github.event.pull_request.title }}"` 는
`echo "제목 $(rm -rf ~)"` 처럼 될 수 있다. 따옴표는 셸이 나중에 해석하는 것이라
이미 들어간 `$( )`·백틱을 막지 못한다.

여기서 세는 것
  · 표현식의 자리와 따옴표 상태 (홑따옴표 안이면 셸이 건드리지 않는다 — 안전)
  · 그 표현식이 남이 바꿀 수 있는 값인지 (제목·본문·브랜치 이름·입력값…)
  · 같은 줄이 `$GITHUB_ENV`·`$GITHUB_OUTPUT` 로 나가는지, eval 로 넘기는지
  · 환경변수로 한 번 옮겨 담은 값(오염 전파)도 따라간다
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

EXPR = re.compile(r"\$\{\{(.*?)\}\}", re.DOTALL)

# (정규식, 분류, 이유) — 위에서부터 먼저 맞는 것을 쓴다
UNTRUSTED = [
    (r"github\.event\.pull_request\.title|github\.event\.issue\.title",
     "title", "PR·이슈 제목은 누구나 쓸 수 있습니다"),
    (r"github\.event\.pull_request\.body|github\.event\.issue\.body|"
     r"github\.event\.comment\.body|github\.event\.review\.body|"
     r"github\.event\.review_comment\.body|github\.event\.discussion(_comment)?\.body|"
     r"github\.event\.pages\[\d+\]\.page_name",
     "body", "본문·코멘트는 누구나 쓸 수 있습니다"),
    (r"github\.head_ref|github\.event\.pull_request\.head\.(ref|label)",
     "branch", "PR 브랜치 이름은 만든 사람이 정합니다"),
    (r"github\.event\.pull_request\.head\.repo|github\.event\.pull_request\.head\.label",
     "branch", "PR 머리의 값은 만든 사람이 정합니다"),
    (r"github\.event\.commits\[\d+\]\.(message|author\.(name|email))|"
     r"github\.event\.head_commit\.(message|author\.(name|email))",
     "body", "커밋 메시지·작성자는 푸시하는 사람이 정합니다"),
    (r"github\.event\.workflow_run\.(head_branch|display_title|head_commit\.message)",
     "body", "앞 워크플로의 값은 그 워크플로를 돌린 사람이 정합니다"),
    (r"github\.event\.client_payload",
     "dispatch", "repository_dispatch 의 payload 는 보낸 쪽이 정합니다"),
    (r"github\.event\.inputs\.|^inputs\.|^inputs\[",
     "input", "워크플로 입력값 — workflow_call 이면 다른 저장소도 부를 수 있습니다"),
    (r"^steps\.[A-Za-z0-9_-]+\.outputs\.|^steps\[",
     "output", "앞 단계가 만든 글자 — 그 단계가 남의 값을 담았다면 같이 오염됩니다"),
    (r"^matrix\.|^matrix\[",
     "matrix", "행렬 값 — 이벤트에서 만든 행렬이면 남이 정합니다"),
    (r"^env\.|^env\[",
     "env", "환경변수 — 어디서 담았는지에 따라 다릅니다"),
    (r"github\.event\.",
     "event", "이벤트 값 — 필드에 따라 남이 정할 수 있습니다"),
]

SAFE_PREFIXES = (
    "github.sha", "github.run_id", "github.run_number", "github.run_attempt",
    "github.repository", "github.repository_owner", "github.workflow",
    "github.job", "github.actor", "github.triggering_actor",
    "github.event.repository.", "github.event.repository_owner",
    "github.ref_name", "github.base_ref", "github.server_url", "github.api_url",
    "secrets.", "vars.", "github.token", "job.status", "github.workspace",
    "github.event.after", "github.event.before", "github.event.pull_request.head.sha",
    "github.event.pull_request.base.sha", "github.event.pull_request.number",
)


@dataclass
class Site:
    expr: str
    start: int
    end: int
    quote: str            # none | single | double | comment
    line_offset: int      # run 글자 안에서의 0부터 줄
    category: str = ""    # title | body | branch | input | output | matrix | env | event | secret | trusted | unknown
    reason: str = ""
    sink: str = ""        # env-file | eval | ""
    line_text: str = ""

    @property
    def untrusted(self) -> bool:
        return self.category in {
            "title", "body", "branch", "dispatch", "input", "output",
            "matrix", "env", "event",
        }

    @property
    def strong(self) -> bool:
        """누가 봐도 남의 값인 것 (제목·본문·브랜치·payload)."""
        return self.category in {"title", "body", "branch", "dispatch"}

    @property
    def code(self) -> str:
        return "${{ " + " ".join(self.expr.split()) + " }}"


def classify(expr: str) -> tuple[str, str]:
    """표현식 하나를 (분류, 이유)로. 모르는 것은 trusted 로 두지 않고 unknown."""
    text = " ".join(expr.split())
    if not text:
        return "unknown", "빈 표현식"
    low = text.lower()
    for pattern, category, reason in UNTRUSTED:
        if category == "event":
            continue
        if re.search(pattern, low):
            return category, reason
    if low.startswith("secrets.") or low.startswith("github.token"):
        return "secret", "시크릿"
    for prefix in SAFE_PREFIXES:
        if low.startswith(prefix):
            return "trusted", ""
    if low in {"github.ref", "github.event_name", "github.event.action"}:
        return "trusted", ""
    if re.search(r"github\.event\.", low):
        return "event", "이벤트 값 — 필드에 따라 남이 정할 수 있습니다"
    return "unknown", ""


def quote_at(text: str, pos: int) -> str:
    """pos 앞까지 읽어 지금이 어떤 인용부호 안인지 돌려준다."""
    state = "none"
    i = 0
    line_start = True
    while i < pos:
        ch = text[i]
        if state == "comment":
            if ch == "\n":
                state = "none"
                line_start = True
            i += 1
            continue
        if state == "single":
            if ch == "'":
                state = "none"
            i += 1
            line_start = ch == "\n"
            continue
        if state == "double":
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                state = "none"
            i += 1
            line_start = ch == "\n"
            continue
        if ch == "#" and (line_start or (i > 0 and text[i - 1] in " \t\n")):
            state = "comment"
            i += 1
            continue
        if ch == "'":
            state = "single"
        elif ch == '"':
            state = "double"
        line_start = ch == "\n"
        i += 1
    return state


def _line_bounds(text: str, pos: int) -> tuple[int, int]:
    start = text.rfind("\n", 0, pos) + 1
    end = text.find("\n", pos)
    return start, (len(text) if end == -1 else end)


def _sink_of(line: str) -> str:
    if re.search(r">>?\s*\"?\$\{?GITHUB_(ENV|OUTPUT|PATH)\}?\"?", line):
        return "env-file"
    if re.search(r"\beval\b|\b(ba)?sh\s+-c\b", line):
        return "eval"
    return ""


def scan(text: str) -> list[Site]:
    """`run:` 한 덩어리에서 표현식 자리를 모두 찾는다."""
    sites: list[Site] = []
    for match in EXPR.finditer(text or ""):
        expr = match.group(1)
        category, reason = classify(expr)
        start, end = _line_bounds(text, match.start())
        line = text[start:end]
        sites.append(Site(
            expr=expr.strip(),
            start=match.start(),
            end=match.end(),
            quote=quote_at(text, match.start()),
            line_offset=text.count("\n", 0, match.start()),
            category=category,
            reason=reason,
            sink=_sink_of(line),
            line_text=line.strip(),
        ))
    return sites


def expressions(text: str) -> list[str]:
    return [m.group(1).strip() for m in EXPR.finditer(text or "")]


def tainted_env(env: dict) -> dict[str, str]:
    """환경변수 값에 남의 값이 들어 있으면 '오염'으로 표시한다."""
    tainted: dict[str, str] = {}
    for name, value in (env or {}).items():
        if not isinstance(value, str):
            continue
        for site in scan(value):
            if site.untrusted:
                tainted[str(name)] = site.reason or "남의 값이 담겼습니다"
                break
    return tainted


def secret_env(env: dict) -> dict[str, str]:
    """환경변수 값이 시크릿인 것 — 이름 → 시크릿 이름."""
    found: dict[str, str] = {}
    for name, value in (env or {}).items():
        if isinstance(value, str):
            match = re.search(r"secrets\.([A-Za-z_][A-Za-z0-9_]*)", value)
            if match:
                found[str(name)] = match.group(1)
    return found


def references(text: str, variable: str) -> str:
    """셸 글자에서 $VAR·${VAR} 를 찾으면 그 조각을 돌려준다."""
    pattern = re.compile(r"\$\{?" + re.escape(variable) + r"\}?(?![A-Za-z0-9_])")
    match = pattern.search(text or "")
    return match.group(0) if match else ""


def reference_quote(text: str, variable: str) -> str:
    """$VAR 참조가 어떤 인용부호 안에 있는지 (없으면 none)."""
    pattern = re.compile(r"\$\{?" + re.escape(variable) + r"\}?(?![A-Za-z0-9_])")
    match = pattern.search(text or "")
    if not match:
        return ""
    return quote_at(text, match.start())


def echo_of(text: str, target: str) -> bool:
    """echo/printf 로 그 값을 화면에 내보내는가."""
    pattern = re.compile(
        r"(?:echo|printf|print)\b[^\n]*" + re.escape(target), re.IGNORECASE)
    return bool(pattern.search(text or ""))


def has_set_x(text: str) -> bool:
    return bool(re.search(r"^\s*set\s+-[a-z]*x[a-z]*\s*$", text or "", re.MULTILINE))


def curl_pipe_shell(text: str) -> str:
    pattern = re.compile(
        r"(?:curl|wget)\b[^\n|]*\|\s*(?:sudo\s+)?(?:ba|z|da)?sh\b", re.IGNORECASE)
    match = pattern.search(text or "")
    return match.group(0).strip() if match else ""


def pipes(text: str) -> list[str]:
    """파이프로 잇는 줄 — `||` 와 `|>` 는 뺀다."""
    out = []
    for line in (text or "").splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        if re.search(r"(?<!\|)\|(?!\|)", stripped):
            out.append(stripped)
    return out


def has_pipefail(text: str) -> bool:
    return bool(re.search(r"set\s+-[a-z]*o\s+pipefail|set\s+-o\s+pipefail", text or ""))


ECHO_WORD = re.compile(r"\b(?:echo|printf|print)\b", re.IGNORECASE)
SECRET_TOKEN = re.compile(
    r"\$\{\{\s*secrets\.[A-Za-z0-9_]*|"
    r"\$\{?[A-Za-z0-9_]*(?:SECRET|TOKEN|PASSWORD|PRIVATE_KEY)[A-Za-z0-9_]*\}?",
    re.IGNORECASE)


def command_sub_spans(line: str) -> list[tuple[int, int]]:
    """한 줄 안의 $( … ) 와 `…` 구간 — 그 안의 값은 '찍히는 값'이 아니라 '쓰는 값'이다."""
    spans: list[tuple[int, int]] = []
    index = 0
    while True:
        start = line.find("$(", index)
        if start == -1:
            break
        depth = 0
        end = len(line)
        for pos in range(start + 1, len(line)):
            if line[pos] == "(":
                depth += 1
            elif line[pos] == ")":
                depth -= 1
                if depth == 0:
                    end = pos + 1
                    break
        spans.append((start, end))
        index = end
    for match in re.finditer(r"`[^`]*`", line):
        spans.append((match.start(), match.end()))
    return spans


def secret_echo(text: str) -> str:
    """시크릿을 '화면에 내보내는' 줄만 고른다.

    `::add-mask::` 는 일부러 가리는 줄이고, `$( … )` 안의 시크릿은 명령에 쓰는 값이라
    찍히는 값이 아니다 — 둘 다 뺀다.
    """
    for line in (text or "").splitlines():
        if "::add-mask::" in line:
            continue
        echo = ECHO_WORD.search(line)
        if not echo:
            continue
        # 파일로 보내는 줄($GITHUB_ENV·$GITHUB_OUTPUT·$GITHUB_PATH)과
        # 다른 명령으로 넘기는 줄(파이프)은 로그에 찍히지 않는다
        if re.search(r">>?\s*\"?\$\{?GITHUB_(ENV|OUTPUT|PATH)", line):
            continue
        if re.search(r"\|\s*\S", line):
            continue
        spans = command_sub_spans(line)
        for match in SECRET_TOKEN.finditer(line, echo.end()):
            if any(start <= match.start() < end for start, end in spans):
                continue
            return line.strip()
    return ""


@dataclass
class ScanResult:
    sites: list[Site] = field(default_factory=list)

    @property
    def injection(self) -> list[Site]:
        return [s for s in self.sites if s.untrusted and s.quote != "single"]
