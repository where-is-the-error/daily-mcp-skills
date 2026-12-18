"""토큰을 '한 줄이 실제로 실행하는 것' 단위로 묶는다.

셸에서 한 줄은 하나의 명령이 아니다. `a | b | c` 는 세 개의 프로세스고,
`a && b` 는 두 개의 문장이며, `x=$(a)` 는 명령 하나를 더 만든다. 이 모듈은
토큰을 **Segment**(단순 명령 하나)로 나누고, 각 Segment 에 다음을 붙인다.

- `argv` — 셸이 아니라 **인자 배열**로 본 몫 (mcp-shell-server 의 태도)
- `connector_before/after` — `&&` · `||` · `|` 중 무엇에 닿아 있는가
- `contexts` — `if` 조건 · `while` 조건 · 반복 몸통 · 함수 안 · `case` 갈래
- `pipeline` / `pipeline_pos` — 같은 파이프라인의 몇 번째인가

`set -e` 는 조건과 `&&`/`||` 왼쪽에서 꺼지고, `local`/`export`/`declare` 는
명령 치환의 종료 상태를 삼킨다. 그 판단은 이 구조 위에서만 할 수 있다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .lexer import Redirect, Token, Word, tokenize

KEYWORDS = {
    "if", "then", "elif", "else", "fi", "while", "until", "for", "select", "in",
    "do", "done", "case", "esac", "function", "{", "}", "!", "time", "coproc",
}

# 세그먼트를 남기지 않는 표지 키워드 (조건·몸통의 경계만 알려 준다)
MARKERS = {"then", "do", "fi", "else", "esac", "done", "in", "}", ";"}

# 조건을 여는 키워드 — 이 세그먼트의 명령은 `set -e` 가 꺼진 자리에서 돈다
COND_OPENERS = {"if", "elif", "while", "until"}

# 명령 이름 앞에 붙어 '실제로 실행되는 것'을 가리는 것들
PREFIX_COMMANDS = ("sudo", "env", "command", "builtin", "exec", "nohup", "nice",
                   "ionice", "stdbuf", "timeout", "time", "xargs", "chronic")

ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\[[^\]]*\])?\+?=")


@dataclass
class Segment:
    argv: list[Word] = field(default_factory=list)
    assigns: list[tuple[str, Word]] = field(default_factory=list)
    redirects: list[Redirect] = field(default_factory=list)
    line: int = 1
    col: int = 0
    index: int = 0
    pipeline: int = 0
    pipeline_pos: int = 0
    pipeline_len: int = 1
    connector_before: str | None = None
    connector_after: str | None = None
    depth: int = 0
    contexts: list[str] = field(default_factory=list)
    keyword: str | None = None

    @property
    def words(self) -> list[Word]:
        return self.argv

    @property
    def command(self) -> str:
        return self.argv[0].text if self.argv else ""

    @property
    def args(self) -> list[Word]:
        return self.argv[1:]

    @property
    def arg_texts(self) -> list[str]:
        return [w.text for w in self.argv[1:]]

    def effective(self) -> tuple[str, list[Word]]:
        """`sudo -u x rm -rf /` → ("rm", ["-rf", "/"])."""
        words = list(self.argv)
        while words:
            base = words[0].text.rsplit("/", 1)[-1]
            if base not in PREFIX_COMMANDS:
                return base, words[1:]
            words = words[1:]
            while words and words[0].text.startswith("-"):
                option = words.pop(0).text
                if option in ("-u", "-g", "-n", "-p", "-C", "--user") and words:
                    words.pop(0)
            if base == "timeout":
                while words and (words[0].text.startswith("-") or
                                 words[0].text.replace(".", "").isdigit()):
                    words.pop(0)
        return "", []

    @property
    def raw(self) -> str:
        pieces = [w.raw for w in self.argv] + [f"{r.fd}{r.op}{r.target.raw}" for r in self.redirects]
        return " ".join(p for p in pieces if p)

    def has_context(self, *names: str) -> bool:
        return any(name in self.contexts for name in names)

    @property
    def in_function(self) -> bool:
        return any(context.startswith("function:") for context in self.contexts)

    @property
    def is_control(self) -> bool:
        """`for f in …`, `case x in` 처럼 명령이 아닌 세그먼트."""
        return self.keyword in ("for", "select", "case", "elif")

    def __str__(self) -> str:  # pragma: no cover
        return self.raw


@dataclass
class SetFlag:
    flag: str
    on: bool
    line: int
    segment: int


@dataclass
class Script:
    src: str
    path: str = ""
    shebang: str = ""
    shebang_interp: str = ""
    tokens: list[Token] = field(default_factory=list)
    segments: list[Segment] = field(default_factory=list)
    functions: list[tuple[str, int]] = field(default_factory=list)
    set_flags: list[SetFlag] = field(default_factory=list)
    heredocs: list[Token] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    source_lines: list[str] = field(default_factory=list)

    @property
    def interpreter(self) -> str:
        """`#!/usr/bin/env zsh` → "zsh", `#!/bin/sh -e` → "sh"."""
        parts = self.shebang_interp.split()
        if not parts:
            return ""
        name = parts[0].rsplit("/", 1)[-1]
        if name == "env":
            for part in parts[1:]:
                if not part.startswith("-"):
                    return part.rsplit("/", 1)[-1]
            return "env"
        return name

    @property
    def is_posix_shell(self) -> bool:
        return self.interpreter in ("sh", "dash", "ash", "busybox", "posh")

    @property
    def line_count(self) -> int:
        return len(self.source_lines)

    def line_text(self, number: int) -> str:
        if 1 <= number <= len(self.source_lines):
            return self.source_lines[number - 1]
        return ""

    def has_set(self, flag: str) -> bool:
        """`set -e` 뒤에 `set +e` 가 없으면 켜진 것으로 본다(마지막 상태)."""
        state = False
        for entry in self.set_flags:
            if entry.flag == flag:
                state = entry.on
        return state

    def first_set_line(self, flag: str) -> int | None:
        for entry in self.set_flags:
            if entry.flag == flag and entry.on:
                return entry.line
        return None

    def commands(self) -> list[Segment]:
        return [s for s in self.segments if not s.is_control]


class _Builder:
    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.segments: list[Segment] = []
        self.functions: list[tuple[str, int]] = []
        self.current = Segment()
        self.depth = 0
        self.blocks: list[dict] = []
        self.func: str | None = None
        self.func_depth: int | None = None
        self.brace_level = 0
        self.func_brace: int | None = None
        self.connector: str | None = None
        self.pipeline_id = 0
        self.pipeline: list[Segment] = []

    def _push(self, kind: str, state: str) -> None:
        self.blocks.append({"kind": kind, "state": state})

    def _pop(self, kind: str) -> None:
        for index in range(len(self.blocks) - 1, -1, -1):
            if self.blocks[index]["kind"] == kind:
                del self.blocks[index:]
                return

    def _contexts(self) -> list[str]:
        out: list[str] = []
        for block in self.blocks:
            kind, state = block["kind"], block["state"]
            if kind in ("if", "elif"):
                out.append("if-cond" if state == "cond" else "if-body")
            elif kind in ("while", "until"):
                out.append("while-cond" if state == "cond" else "while-body")
            elif kind == "for":
                out.append("for-words" if state == "words" else "for-body")
            elif kind == "case":
                out.append("case-pattern" if state == "pattern" else "case-body")
        if self.depth > 0:
            out.append("subshell")
        if self.func:
            out.append(f"function:{self.func}")
        return out

    # ------------------------------------------------------------ 파이프라인
    def _flush(self) -> None:
        seg = self.current
        if seg.argv or seg.assigns or seg.redirects:
            seg.index = len(self.segments)
            seg.contexts = self._contexts()
            seg.depth = self.depth
            seg.connector_before = self.connector
            self.segments.append(seg)
            if self.pipeline and self.connector in ("|", "|&"):
                self.pipeline.append(seg)
            else:
                if self.pipeline:
                    self._close_pipeline()
                self.pipeline = [seg]
        self.current = Segment()

    def _close_pipeline(self) -> None:
        for position, seg in enumerate(self.pipeline):
            seg.pipeline = self.pipeline_id
            seg.pipeline_pos = position
            seg.pipeline_len = len(self.pipeline)
        self.pipeline_id += 1
        self.pipeline = []

    # ------------------------------------------------------------ 키워드
    def _mark(self, text: str, seg: Segment) -> bool:
        """키워드 하나를 상태에 반영한다. True 면 세그먼트에 붙일 표지다."""
        if text == "if":
            self._push("if", "cond")
            return True
        if text in ("while", "until"):
            self._push(text, "cond")
            return True
        if text in ("for", "select"):
            self._push("for", "words")
            return True
        if text == "case":
            self._push("case", "subject")
            return True
        if text == "elif":
            for block in reversed(self.blocks):
                if block["kind"] in ("if", "elif"):
                    block["kind"] = "elif"
                    block["state"] = "cond"
                    break
            return True
        if text in ("then", "else"):
            for block in reversed(self.blocks):
                if block["kind"] in ("if", "elif"):
                    block["state"] = "body"
                    break
            return False
        if text == "fi":
            self._pop("if")
            return False
        if text == "do":
            for block in reversed(self.blocks):
                if block["kind"] in ("while", "until", "for"):
                    block["state"] = "body"
                    break
            return False
        if text == "done":
            self._pop("while")
            self._pop("until")
            self._pop("for")
            return False
        if text == "in":
            for block in reversed(self.blocks):
                if block["kind"] == "case":
                    block["state"] = "pattern"
                    break
            return False
        if text == "esac":
            self._pop("case")
            return False
        if text == "{":
            self.brace_level += 1
            self._push("group", "body")
            return False
        if text == "}":
            self.brace_level = max(0, self.brace_level - 1)
            self._pop("group")
            if self.func and self.func_brace is not None and self.brace_level <= self.func_brace:
                self.func = None
                self.func_depth = None
                self.func_brace = None
            return False
        return True   # `!`, `time`, `function` — 뒤 명령을 그대로 본다

    # ------------------------------------------------------------ 본체
    def run(self) -> list[Segment]:
        i = 0
        tokens = self.tokens
        while i < len(tokens):
            token = tokens[i]
            if token.kind == "newline":
                if self.current.argv or self.current.assigns or self.current.redirects:
                    self._flush()
                if self.pipeline and self.connector not in ("|", "|&"):
                    self._close_pipeline()
                self.connector = None
                i += 1
                continue
            if token.kind == "heredoc":
                i += 1
                continue
            if token.kind == "op":
                i = self._handle_op(tokens, i)
                continue
            word = token.word
            if word is None:
                i += 1
                continue
            if not self.current.argv and self.current.keyword is None and word.text in KEYWORDS:
                if word.text == "function":     # `function name {`
                    self.current.keyword = "function"
                    i += 1
                    if i < len(tokens) and tokens[i].kind == "word":
                        name = tokens[i].word.text
                        self.functions.append((name, tokens[i].line))
                        self.func = name
                        self.func_depth = self.depth
                        self.func_brace = self.brace_level
                        i += 1
                    self.current = Segment()
                    continue
                keep = self._mark(word.text, self.current)
                if keep:
                    self.current.keyword = word.text
                    self.current.line = token.line
                    self.current.col = token.col
                i += 1
                if not keep:
                    if self.current.argv or self.current.assigns or self.current.redirects:
                        self._flush()
                    self.current = Segment()
                continue
            if not self.current.argv and not self.current.assigns and ASSIGN_RE.match(word.raw):
                self.current.line = token.line
                self.current.col = token.col
                self.current.assigns.append((word.raw.split("=", 1)[0], word))
                i += 1
                continue
            if not self.current.argv:
                self.current.line = token.line
                self.current.col = token.col
            if word.text == "in" and self.current.keyword in ("for", "select", "case"):
                self._mark("in", self.current)
            self.current.argv.append(word)
            i += 1
        if self.current.argv or self.current.assigns or self.current.redirects:
            self._flush()
        if self.pipeline:
            self._close_pipeline()
        return self.segments

    def _handle_op(self, tokens: list[Token], i: int) -> int:
        token = tokens[i]
        op = token.value
        if op == "(":
            if len(self.current.argv) == 1 and not self.current.assigns and \
                    i + 1 < len(tokens) and tokens[i + 1].kind == "op" and tokens[i + 1].value == ")":
                name = self.current.argv[0].text
                self.functions.append((name, self.current.line))
                self.func = name
                self.func_depth = self.depth
                self.func_brace = self.brace_level
                self.current = Segment()
                return i + 2
            self.depth += 1
            self.connector = "("
            return i + 1
        if op == ")":
            self.current.connector_after = ")"
            self._flush()
            self.depth = max(0, self.depth - 1)
            self.connector = ")"
            return i + 1
        if op in (";", "&", ";;", ";&", ";;&"):
            self.current.connector_after = op
            self._flush()
            if self.pipeline:
                self._close_pipeline()
            self.connector = op
            return i + 1
        if op in ("&&", "||", "|", "|&"):
            self.current.connector_after = op
            self._flush()
            self.connector = op
            return i + 1
        if op in (">", ">>", "<", "<<", "<<-", "<<<", "<&", ">&", "<>", ">|", "&>", "&>>"):
            fd = ""
            if self.current.argv and self.current.argv[-1].text.isdigit() and \
                    self.current.argv[-1].col + len(self.current.argv[-1].raw) == token.col:
                fd = self.current.argv.pop().text
            if i + 1 < len(tokens) and tokens[i + 1].kind == "word":
                self.current.redirects.append(Redirect(op, fd, tokens[i + 1].word, token.line))
                return i + 2
            return i + 1
        return i + 1


def parse(src: str, path: str = "") -> Script:
    script = Script(src=src, path=path)
    script.source_lines = src.split("\n")
    if script.source_lines and script.source_lines[-1] == "":
        script.source_lines = script.source_lines[:-1]
    lines = src.splitlines()
    if lines and lines[0].startswith("#!"):
        script.shebang = lines[0].strip()
        script.shebang_interp = lines[0][2:].strip()
    try:
        script.tokens = tokenize(src)
    except ValueError as exc:
        script.errors.append(str(exc))
        script.tokens = []
    builder = _Builder(script.tokens)
    script.segments = builder.run()
    script.functions = builder.functions
    script.heredocs = [t for t in script.tokens if t.kind == "heredoc"]
    script.set_flags = _collect_set_flags(script.segments)
    return script


def _collect_set_flags(segments: list[Segment]) -> list[SetFlag]:
    flags: list[SetFlag] = []
    for seg in segments:
        command, args = seg.effective()
        if command != "set":
            continue
        texts = [w.text for w in args]
        index = 0
        while index < len(texts):
            text = texts[index]
            if text in ("-o", "+o") and index + 1 < len(texts):
                flags.append(SetFlag(texts[index + 1], text == "-o", seg.line, seg.index))
                index += 2
                continue
            if text.startswith(("-", "+")) and len(text) > 1:
                on = text[0] == "-"
                for ch in text[1:]:
                    if ch == "o":
                        if index + 1 < len(texts):
                            flags.append(SetFlag(texts[index + 1], on, seg.line, seg.index))
                            index += 1
                        continue
                    name = {"e": "errexit", "u": "nounset", "x": "xtrace", "f": "noglob",
                            "n": "noexec", "v": "verbose", "C": "noclobber"}.get(ch)
                    if name:
                        flags.append(SetFlag(name, on, seg.line, seg.index))
            index += 1
    return flags
