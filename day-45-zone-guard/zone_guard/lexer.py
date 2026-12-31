"""마스터 파일 렉서 — 논리 줄(괄호로 이어진 여러 물리 줄)과 토큰을 만든다.

- `;` 바깥은 줄 끝까지 주석
- `"..."` 안은 공백·`;`·`(`가 글자다. 따옴표는 줄을 넘지 않는다(RFC 1035)
- `(...)` 안의 줄바꿈은 공백 하나와 같다
- 이스케이프 `\\X` · `\\DDD` 는 토큰 안에 그대로 남긴다(해석은 이름·RDATA 파서가)
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Token:
    text: str
    quoted: bool = False
    col: int = 0


@dataclass
class LogicalLine:
    tokens: list[Token]
    start_line: int
    end_line: int
    indented: bool = False


@dataclass
class LexIssue:
    rule: str
    line: int
    detail: str


@dataclass
class LexResult:
    lines: list[LogicalLine] = field(default_factory=list)
    issues: list[LexIssue] = field(default_factory=list)


def lex(text: str) -> LexResult:
    result = LexResult()
    physical = text.split("\n")
    buf: list[Token] = []
    in_paren = False
    start_line = 0
    indented = False
    paren_line = 0

    for lineno, raw in enumerate(physical, start=1):
        line = raw[:-1] if raw.endswith("\r") else raw
        if not buf and not in_paren:
            start_line = lineno
            indented = bool(line[:1] in (" ", "\t"))
        cur: list[str] = []
        cur_quoted = False
        cur_started = False
        cur_col = 0
        in_quote = False
        j = 0
        n = len(line)
        while j < n:
            c = line[j]
            if in_quote:
                if c == "\\" and j + 1 < n:
                    cur.append(line[j:j + 2])
                    j += 2
                    continue
                if c == '"':
                    in_quote = False
                    j += 1
                    continue
                cur.append(c)
                j += 1
                continue
            if c == ";":
                break
            if c in " \t":
                if cur_started:
                    buf.append(Token("".join(cur), cur_quoted, cur_col))
                    cur, cur_quoted, cur_started = [], False, False
                j += 1
                continue
            if c == "(":
                if cur_started:
                    buf.append(Token("".join(cur), cur_quoted, cur_col))
                    cur, cur_quoted, cur_started = [], False, False
                if in_paren:
                    result.issues.append(LexIssue("syntax-paren-nested", lineno,
                                                  "괄호 안에 ( 를 또 열었다"))
                else:
                    in_paren = True
                    paren_line = lineno
                j += 1
                continue
            if c == ")":
                if cur_started:
                    buf.append(Token("".join(cur), cur_quoted, cur_col))
                    cur, cur_quoted, cur_started = [], False, False
                if in_paren:
                    in_paren = False
                else:
                    result.issues.append(LexIssue("syntax-stray-close-paren", lineno,
                                                  "여는 ( 없이 ) 가 나왔다"))
                j += 1
                continue
            if c == '"':
                if not cur_started:
                    cur_col = j + 1
                    cur_started = True
                cur_quoted = True
                in_quote = True
                j += 1
                continue
            if c == "\\" and j + 1 < n:
                if not cur_started:
                    cur_col = j + 1
                    cur_started = True
                cur.append(line[j:j + 2])
                j += 2
                continue
            if not cur_started:
                cur_col = j + 1
                cur_started = True
            cur.append(c)
            j += 1
        if in_quote:
            result.issues.append(LexIssue("syntax-unterminated-quote", lineno,
                                          "따옴표 문자열이 줄 끝까지 닫히지 않았다"))
            in_quote = False
        if cur_started:
            buf.append(Token("".join(cur), cur_quoted, cur_col))
        if not in_paren:
            if buf:
                result.lines.append(LogicalLine(buf, start_line, lineno, indented))
            buf = []
            indented = False

    if in_paren:
        result.issues.append(LexIssue("syntax-paren-unbalanced", paren_line or start_line,
                                      "여는 ( 가 파일 끝까지 닫히지 않았다"))
        if buf:
            result.lines.append(LogicalLine(buf, start_line, len(physical), indented))
    return result
