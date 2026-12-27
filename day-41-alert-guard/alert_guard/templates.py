"""Prometheus 알림 템플릿(`{{ … }}`) 정적 검사 — Go text/template 문법의 일부만 본다.

Prometheus 는 규칙 파일을 읽을 때 템플릿을 파싱하고, 알림 규칙의 `labels`·`annotations`
값을 Go 템플릿으로 만든다. 여기서는 실제로 렌더링하지 않고, 괄호·제어문·변수·함수 이름·
`$labels` 참조가 식의 출력 라벨과 맞는지만 본다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .promql import LabelInfo, valid_label_name

GLOBAL_VARS = {"$value", "$labels", "$externalLabels", "$externalURL"}
CONTROL_WORDS = {"if", "else", "end", "range", "with", "define", "template", "block", "break", "continue"}
HUMANIZE_FUNCS = {
    "humanize", "humanize1024", "humanizeDuration", "humanizePercentage", "humanizeTimestamp",
    "printf", "toTime", "round", "humanizeDuration",
}

# Prometheus template/template.go 의 FuncMap + Go text/template 내장 함수
TEMPLATE_FUNCS = {
    # Prometheus
    "first", "label", "value", "strvalue", "args", "reReplaceAll", "safeHtml", "match", "title",
    "toUpper", "toLower", "graphLink", "tableLink", "sortByLabel", "stripPort", "stripDomain",
    "humanize", "humanize1024", "humanizeDuration", "humanizePercentage", "humanizeTimestamp",
    "toTime", "parseDuration", "now", "query", "toJson", "pathPrefix",
    # Go 내장
    "and", "or", "not", "len", "index", "slice", "print", "printf", "println", "html", "js",
    "urlquery", "call", "eq", "ne", "lt", "le", "gt", "ge",
}

_LABEL_REF = re.compile(r"\$labels\.([A-Za-z0-9_\-\.]+)")
_BAD_LABEL_REF = re.compile(r"\$label\.([A-Za-z0-9_]+)")
_VAR = re.compile(r"\$[A-Za-z_][A-Za-z0-9_]*")
_ASSIGN = re.compile(r"(\$[A-Za-z_][A-Za-z0-9_]*(?:\s*,\s*\$[A-Za-z_][A-Za-z0-9_]*)?)\s*:?=")


@dataclass
class TemplateIssue:
    rule_id: str
    detail: str


@dataclass
class TemplateReport:
    issues: list[TemplateIssue] = field(default_factory=list)
    chunks: int = 0

    def add(self, rule_id: str, detail: str) -> None:
        self.issues.append(TemplateIssue(rule_id, detail))


def _split_pipeline(expr: str) -> list[str]:
    """`|` 로 나눈다 — 문자열·괄호 안의 `|` 는 무시."""
    parts: list[str] = []
    depth = 0
    quote: str | None = None
    current: list[str] = []
    i = 0
    while i < len(expr):
        ch = expr[i]
        if quote:
            current.append(ch)
            if ch == "\\" and i + 1 < len(expr):
                current.append(expr[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in "\"'`":
            quote = ch
            current.append(ch)
        elif ch in "([{":
            depth += 1
            current.append(ch)
        elif ch in ")]}":
            depth -= 1
            current.append(ch)
        elif ch == "|" and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(ch)
        i += 1
    parts.append("".join(current))
    return [p.strip() for p in parts if p.strip()]


def _first_token(stage: str) -> tuple[str | None, str]:
    """파이프 단계의 첫 토큰 → (함수 후보 이름, 나머지)."""
    s = stage.strip()
    if not s:
        return None, ""
    m = re.match(r"[A-Za-z_][A-Za-z0-9_]*", s)
    if not m:
        return None, s
    word = m.group(0)
    rest = s[m.end():]
    return word, rest


def analyze_template(text: str, *, is_label: bool, label_info: LabelInfo | None = None,
                     rule_labels: set[str] | None = None, where_name: str = "") -> TemplateReport:
    report = TemplateReport()
    if not isinstance(text, str):
        return report
    if not is_label and len(text) > 500:
        report.add("template-annotation-too-long", f"{where_name}: 주석 {len(text)}자 (> 500)")
    if "{{" not in text:
        return report
    rule_labels = rule_labels or set()
    stack: list[str] = []
    declared: set[str] = set()
    i = 0
    n = len(text)
    while i < n:
        open_at = text.find("{{", i)
        if open_at == -1:
            break   # `}}` 만 있는 글자는 Go 템플릿에서 그냥 글자다 (JSON 조각 등)
        end_at = text.find("}}", open_at + 2)
        if end_at == -1:
            report.add("template-unclosed", f"{where_name}: `{{{{` 가 닫히지 않았다")
            break
        report.chunks += 1
        raw_action = text[open_at + 2:end_at]
        action = raw_action.strip()
        if action.startswith("-"):
            action = action[1:].strip()
        if action.endswith("-"):
            action = action[:-1].strip()
        if action.startswith("/*") and action.endswith("*/"):
            i = end_at + 2
            continue
        if not action:
            report.add("template-empty", f"{where_name}: 빈 템플릿 {{{{ }}}}")
            i = end_at + 2
            continue
        # 제어문
        first_word = action.split(None, 1)[0]
        if first_word in CONTROL_WORDS:
            _check_control(first_word, action, stack, declared, report, where_name)
            if is_label and first_word in ("if", "range", "with"):
                report.add("template-control-in-label", f"{where_name}: labels 안 `{{{{ {first_word} … }}}}`")
            i = end_at + 2
            continue
        if first_word == "else":
            i = end_at + 2
            continue
        if is_label and ("$value" in action or " $value " in action or action.startswith("$value")):
            report.add("template-value-in-label", f"{where_name}: labels 에 `$value`")
        # 할당문 `$x := …`
        assign = _ASSIGN.search(action)
        if assign:
            for var in assign.group(1).split(","):
                declared.add(var.strip())
        # 변수
        for var in _VAR.findall(action):
            if var in GLOBAL_VARS or var in declared:
                continue
            if var.startswith("$labels"):
                continue
            report.add("template-unknown-variable", f"{where_name}: 모르는 변수 {var} — `$labels`·`$value`·`$externalLabels`·`$externalURL`")
        # $labels 참조
        for bad in _BAD_LABEL_REF.findall(action):
            report.add("template-bad-labels-ref", f"{where_name}: `$label.{bad}` → `$labels.{bad}`")
        for ref in _LABEL_REF.findall(action):
            if "-" in ref or "." in ref or not valid_label_name(ref):
                report.add("template-bad-labels-ref",
                           f"{where_name}: `$labels.{ref}` — 라벨 이름은 글자·숫자·밑줄만 (`index $labels \"{ref}\"`)")
                continue
            if label_info is not None:
                if ref in label_info.excluded or (label_info.closed is not None and ref not in label_info.closed
                                                  and ref not in rule_labels):
                    report.add("template-label-absent",
                               f"{where_name}: `$labels.{ref}` 를 식이 남기지 않는다 — 빈 값으로 렌더링된다")
        if "$labels." in action and _LABEL_REF.search(action) is None and not self_ok(action):
            report.add("template-bad-labels-ref", f"{where_name}: `$labels.` 뒤에 라벨 이름이 없다")
        # 함수
        for stage in _split_pipeline(action):
            word, _ = _first_token(stage)
            if word is None or word in CONTROL_WORDS or word in ("true", "false", "nil"):
                continue
            if word in TEMPLATE_FUNCS:
                if word == "query":
                    report.add("template-query-function", f"{where_name}: 템플릿 `query` 함수")
                continue
            # 변수·필드·리터럴이면 함수 이름이 아니다
            if stage.lstrip().startswith(("$", ".", '"', "'", "`", "(", ")", "[", "]")):
                continue
            if re.match(r"^-?\d", stage.lstrip()):
                continue
            # `eq .Status ...` 처럼 소문자 키워드가 아닌, 모르는 함수 이름
            report.add("template-unknown-function", f"{where_name}: 템플릿 함수 `{word}` 는 Prometheus 기본 함수에 없다")
        i = end_at + 2
    if stack:
        report.add("template-unbalanced-control", f"{where_name}: `{{{{ {stack[-1]} }}}}` 가 `end` 로 닫히지 않았다")
    if not is_label and "$value" in text and not any(f in text for f in HUMANIZE_FUNCS):
        report.add("template-humanize-missing", f"{where_name}: `$value` 를 사람이 읽는 형식 없이 쓴다")
    return report


def self_ok(action: str) -> bool:
    """`$labels.foo` 가 있거나 `$labels` 자체만 쓰였는지."""
    return "$labels" not in action or "$labels." in action


def _check_control(word: str, action: str, stack: list[str], declared: set[str], report: TemplateReport,
                   where_name: str) -> None:
    if word in ("if", "range", "with"):
        stack.append(word)
        assign = _ASSIGN.search(action)
        if assign:
            for var in assign.group(1).split(","):
                declared.add(var.strip())
        # range 의 `$k, $v :=` 는 선언으로 본다
        m = re.search(r"(\$[A-Za-z_][A-Za-z0-9_]*)\s*,\s*(\$[A-Za-z_][A-Za-z0-9_]*)\s*:=", action)
        if m:
            declared.add(m.group(1))
            declared.add(m.group(2))
    elif word == "end":
        if not stack:
            report.add("template-unbalanced-control", f"{where_name}: `end` 가 여는 제어문보다 많다")
        else:
            stack.pop()
    elif word == "else":
        if not stack:
            report.add("template-unbalanced-control", f"{where_name}: `else` 가 여는 제어문 밖에 있다")
    elif word in ("define", "template", "block"):
        # define 은 다른 템플릿을 정의한다 — 짝은 end
        stack.append(word)
