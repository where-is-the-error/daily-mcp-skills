"""스크립트 하나를 읽고 규칙 98종을 적용한다.

판정은 **줄 단위**로 남는다. 같은 규칙이 여러 줄에 걸리면 줄마다 하나씩이고,
같은 줄에 같은 규칙은 한 번만이다. 점수는 막음 -25 · 주의 -8 · 참고 0.
막음이 하나라도 있으면 '보류', 주의만 있으면 '주의', 없으면 '통과'다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import rules as rules_mod
from .expand import predict
from .lexer import DOUBLE, NONE, Part
from .parser import Script, Segment, parse

BLOCK, WARN, NOTE = rules_mod.BLOCK, rules_mod.WARN, rules_mod.NOTE

DESTRUCTIVE = {"rm", "rmdir", "mv", "cp", "ln", "chmod", "chown", "install",
               "tee", "truncate", "rsync", "shred", "unlink", "mkdir", "touch", "scp"}
STDIN_READERS = {"cat", "ssh", "mysql", "psql", "sqlite3", "gzip", "gunzip", "tar"}
SECRET_NAME = re.compile(
    r"(PASS|PASSWD|PASSWORD|TOKEN|SECRET|API_?KEY|ACCESS_?KEY|PRIVATE|CREDENTIAL|AUTH|COOKIE|SESSION)",
    re.IGNORECASE)
TOKEN_PATTERNS = [
    ("ghp_", re.compile(r"ghp_[A-Za-z0-9]{20,}")),
    ("github_pat_", re.compile(r"github_pat_[A-Za-z0-9_]{20,}")),
    ("sk-", re.compile(r"\bsk-[A-Za-z0-9]{20,}")),
    ("AKIA", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("xox", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}")),
    ("AIza", re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}")),
    ("https://user:pass@", re.compile(r"https?://[^/\s:@]+:[^/\s@]+@")),
]
ANSI = re.compile(r"(\\033\[|\\e\[|\x1b\[)")


@dataclass
class Finding:
    rule: str
    line: int
    evidence: str
    detail: str = ""
    fix_hint: str = ""

    @property
    def severity(self) -> str:
        return rules_mod.RULES[self.rule].severity

    @property
    def area(self) -> str:
        return rules_mod.RULES[self.rule].area

    @property
    def title(self) -> str:
        return rules_mod.RULES[self.rule].title


@dataclass
class Audit:
    script: Script
    findings: list[Finding] = field(default_factory=list)
    argv: list[tuple[int, list[str], list[str]]] = field(default_factory=list)

    def by_rule(self, rule: str) -> list[Finding]:
        return [f for f in self.findings if f.rule == rule]

    def has(self, rule: str) -> bool:
        return any(f.rule == rule for f in self.findings)

    @property
    def counts(self) -> dict[str, int]:
        out = {BLOCK: 0, WARN: 0, NOTE: 0}
        for finding in self.findings:
            out[finding.severity] += 1
        return out

    @property
    def score(self) -> int:
        counts = self.counts
        return max(0, 100 - 25 * counts[BLOCK] - 8 * counts[WARN])

    @property
    def verdict(self) -> str:
        counts = self.counts
        if counts[BLOCK]:
            return "보류"
        if counts[WARN]:
            return "주의"
        return "통과"

    @property
    def rules_hit(self) -> list[str]:
        seen: list[str] = []
        for finding in self.findings:
            if finding.rule not in seen:
                seen.append(finding.rule)
        return seen

    def area_counts(self) -> dict[str, dict[str, int]]:
        out = {area: {BLOCK: 0, WARN: 0, NOTE: 0} for area in rules_mod.AREA_ORDER}
        for finding in self.findings:
            out[finding.area][finding.severity] += 1
        return out

    def sorted_findings(self) -> list[Finding]:
        order = {area: i for i, area in enumerate(rules_mod.AREA_ORDER)}
        rank = {BLOCK: 0, WARN: 1, NOTE: 2}
        return sorted(self.findings, key=lambda f: (order[f.area], rank[f.severity], f.line))

    def to_dict(self) -> dict:
        return {
            "score": self.score,
            "verdict": self.verdict,
            "counts": self.counts,
            "rules_hit": self.rules_hit,
            "findings": [{"rule": f.rule, "line": f.line, "evidence": f.evidence}
                         for f in self.findings],
        }


def _all_words(seg: Segment) -> list:
    return list(seg.argv) + [word for _, word in seg.assigns]


class _Auditor:
    def __init__(self, script: Script, values: dict[str, str] | None = None):
        self.script = script
        self.values = values or {}
        self.audit = Audit(script)
        self.seen: set[tuple[str, int]] = set()
        self.total_commands = len(script.commands())
        self.has_trap_exit = False
        self.has_trap = False
        self.has_umask = False
        self.has_pipefail = script.has_set("pipefail")
        self.has_errexit = script.has_set("errexit")
        self.creates_files: list[Segment] = []
        self.has_stdin_read = False
        self.has_arg_check = False
        self.has_exit2 = False
        self.has_version = False
        self.has_usage = False
        self.has_file_at = False
        self.has_errexit_trap = False
        self.subshell_assigns: dict[str, int] = {}
        self.uses: set[str] = set()
        self.constants: set[str] = set()
        self.mktemps: list[Segment] = []
        self.bracket_lines: set[int] = set()

    # ------------------------------------------------------------ 기반
    def add(self, rule: str, line: int, evidence: str, detail: str = "", fix: str = "") -> None:
        key = (rule, line)
        if key in self.seen:
            return
        self.seen.add(key)
        spec = rules_mod.RULES[rule]
        self.audit.findings.append(Finding(rule, line, evidence.strip()[:220], detail,
                                           fix or spec.fix))

    def _word_has_secret_name(self, seg: Segment) -> list[str]:
        names = []
        for word in seg.argv:
            for exp in word.exps:
                if exp.kind == "param" and SECRET_NAME.search(exp.name or ""):
                    names.append(exp.name)
        return names

    def _is_secret_word(self, word) -> bool:
        return any(SECRET_NAME.search(e.name or "") for e in word.exps if e.kind == "param")

    # ------------------------------------------------------------ 첫 훑기
    def prescan(self) -> None:
        script = self.script
        for seg in script.segments:
            command, args = seg.effective()
            texts = [w.text for w in args]
            if command == "trap":
                self.has_trap = True
                if any(t in ("EXIT", "0") for t in texts):
                    self.has_trap_exit = True
            if command == "umask":
                self.has_umask = True
            for name, word in seg.assigns:
                if word.is_literal and seg.depth == 0 and not seg.has_context("if-cond", "while-cond"):
                    self.constants.add(name)
            if command in ("mkdir", "touch") or any(r.op in (">", ">>") for r in seg.redirects):
                self.creates_files.append(seg)
            if any("mktemp" in e.inner for word in _all_words(seg) for e in word.exps
                   if e.kind in ("cmdsub", "backtick")):
                self.mktemps.append(seg)
            if any("$#" in w.raw or "${#" in w.raw for w in seg.argv):
                self.has_arg_check = True
            if any(e.op == ":?" and e.name in ("1", "2") for w in seg.argv for e in w.exps):
                self.has_arg_check = True
            if command == "exit" and texts[:1] == ["2"]:
                self.has_exit2 = True
            for word in seg.argv:
                if "--version" in word.text:
                    self.has_version = True
                if "--help" in word.text or "-h" == word.text:
                    self.has_usage = True
                if "--file" in word.text or "@" in word.text and word.text.startswith("@"):
                    self.has_file_at = True
                for exp in word.exps:
                    if exp.kind == "param":
                        self.uses.add(exp.name)
            if command == "usage":
                self.has_usage = True
            if seg.has_context("subshell") or seg.pipeline_len > 1:
                for name, _ in seg.assigns:
                    self.subshell_assigns.setdefault(name, seg.line)
            if any("ERR" in w.text for w in seg.argv) and command == "trap":
                self.has_errexit_trap = True

    # ------------------------------------------------------------ 영역별
    def mark_double_brackets(self) -> None:
        """`[[ … ]]` 안은 쪼개지지 않는다 — 그 줄은 인용 규칙에서 뺀다."""
        open_at = None
        for seg in self.script.segments:
            raws = [word.raw for word in seg.argv]
            if open_at is None and any(raw == "[[" for raw in raws):
                open_at = seg.line
            if open_at is not None:
                self.bracket_lines.add(seg.line)
                if any(raw == "]]" or raw.endswith("]]") for raw in raws):
                    open_at = None
                    for line in range(0, 0):
                        pass

    def head(self) -> None:
        script = self.script
        if not script.commands():
            return
        if not script.shebang:
            self.add("head-no-shebang", 1, script.line_text(1) or "(첫 줄 비어 있음)")
        elif not script.shebang.startswith("#!"):
            self.add("head-no-shebang", 1, script.line_text(1))
        elif script.shebang_interp.startswith("/bin/bash") or \
                script.shebang_interp.startswith("/usr/bin/bash"):
            self.add("head-bin-bash", 1, script.shebang)
        if not self.has_errexit:
            self.add("head-no-errexit", 1, script.shebang or script.line_text(1))
        if not script.has_set("nounset"):
            self.add("head-no-nounset", 1, script.shebang or "(머리글)")
        if not script.has_set("pipefail") and not script.is_posix_shell:
            self.add("head-no-pipefail", 1, script.shebang or "(머리글)")
        line = script.first_set_line("errexit")
        non_set = [seg.line for seg in script.commands() if seg.effective()[0] != "set"]
        first_command = non_set[0] if non_set else 1
        if line is not None and line > first_command - 1 and line > 2 and \
                any(seg.line < line for seg in script.commands() if seg.effective()[0] != "set"):
            self.add("head-errexit-late", line, script.line_text(line))
        header = " ".join(script.source_lines[:15]).lower()
        if not re.search(r"(bash\s*\d|bash\s*[≥>]|posix|requires?\s+bash|needs\s+bash|sh\s+only)", header):
            self.add("head-no-floor", 1, script.shebang or "(머리글)")
        for seg in script.segments:
            if seg.command == "set" and "x" in "".join(w.text for w in seg.args).lstrip("-+"):
                if not seg.has_context("if-cond", "while-cond") and seg.connector_before not in ("&&", "||"):
                    self.add("head-xtrace", seg.line, script.line_text(seg.line))
        if "\r\n" in script.src:
            self.add("head-crlf", 1, script.line_text(1))

    def quote(self) -> None:
        script = self.script
        in_bash = script.interpreter in ("bash", "zsh", "ksh")
        for seg in script.segments:
            if seg.line in self.bracket_lines:
                continue                          # [[ … ]] 안은 쪼개지지 않는다
            raw_command = seg.argv[0].text.rsplit("/", 1)[-1] if seg.argv else ""
            command, args = seg.effective()
            line_text = script.line_text(seg.line)
            for position, word in enumerate(seg.argv):
                is_test = raw_command in ("[", "test")
                if raw_command == "[[":
                    continue
                if seg.keyword in ("for", "select"):
                    continue                      # 목록은 quote-for-list 가 본다
                if position == 0:
                    continue                      # 명령 이름 자리($CMD …)는 일부러 쪼갠다
                if raw_command in ("exit", "return", "shift"):
                    continue                      # 숫자 하나라 쪼갤 것이 없다
                if command in DESTRUCTIVE and position > 0 and self._empty_plus_slash(word):
                    self.add("quote-rm-glob-empty", seg.line, line_text, detail=word.raw)
                if any("[*]" in e.text for e in word.exps):
                    self.add("quote-array-star", seg.line, line_text, detail=word.raw)
                if raw_command == "printf" and position == 1 and word.exps:
                    self.add("quote-printf-format", seg.line, line_text, detail=word.raw)
                if raw_command == "echo" and position >= 1 and word.exps and \
                        not self._is_secret_word(word):
                    self.add("quote-echo-dash", seg.line, line_text)
                if is_test and any(e.splittable for e in word.exps) and not (
                        in_bash and "[[" in line_text):
                    self.add("quote-test-unquoted", seg.line, line_text)
                splittable = [e for e in word.exps if e.splittable]
                if not splittable:
                    continue
                if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", word.raw):
                    continue
                if is_test:
                    continue
                if command in DESTRUCTIVE and position > 0:
                    self.add("quote-unquoted-destructive", seg.line, line_text,
                             detail=f"{command} 의 인자 {word.raw}")
                elif raw_command == "cd" and position > 0:
                    self.add("quote-cd-unquoted", seg.line, line_text, detail=word.raw)
                else:
                    self.add("quote-unquoted-var", seg.line, line_text, detail=word.raw)
                if any(e.kind == "cmdsub" for e in splittable):
                    self.add("quote-cmdsub-unquoted", seg.line, line_text, detail=word.raw)
                if self.values:
                    prediction = predict(word, self.values)
                    if prediction.count is not None and prediction.count > 1:
                        self.add("quote-word-count", seg.line, line_text,
                                 detail=" | ".join(prediction.fields))
            if seg.keyword == "for":
                for word in seg.argv:
                    if any("[@]" in e.text or "[*]" in e.text for e in word.exps):
                        continue                  # 배열은 이미 낱개다
                    if word.exps and any(e.splittable for e in word.exps):
                        self.add("quote-for-list", seg.line, line_text, detail=word.raw)
            if seg.assigns and seg.argv and seg.argv[0].exps and \
                    not any(p.text for p in seg.argv[0].parts if hasattr(p, "quoted")):
                self.add("quote-assign-split", seg.line, line_text)
            for redirect in seg.redirects:
                if redirect.op in (">", ">>") and redirect.target.exps and \
                        any(e.splittable for e in redirect.target.exps):
                    self.add("quote-unquoted-var", seg.line, line_text,
                             detail=redirect.target.raw)
        for token in script.heredocs:
            if not token.quoted_delim and re.search(r"[$`]", token.body):
                self.add("quote-heredoc-expand", token.line, token.value,
                         detail="본문에 `$`·역따옴표가 있다")
        for seg in script.segments:
            if seg.command in ("rm", "mv") and any(w.has_glob for w in seg.args):
                force = any(t.startswith("-") and "f" in t for t in seg.arg_texts)
                if not force:
                    self.add("quote-glob-literal", seg.line, script.line_text(seg.line))

    @staticmethod
    def _empty_plus_slash(word) -> bool:
        """`rm -rf "$D"/*` — D 가 비면 `/*` 가 된다. 인용 여부와 상관없이 위험하다."""
        pieces = word.pieces
        for index, piece in enumerate(pieces):
            if isinstance(piece, Part) or piece.op == ":?":
                continue
            if any(isinstance(p, Part) and p.text for p in pieces[:index]):
                continue                      # 앞에 글자가 있으면 접미사 위험이 아니다
            rest = [p for p in pieces[index + 1:] if isinstance(p, Part)]
            text = "".join(p.text for p in rest)
            unquoted = all(p.quoted == NONE for p in rest)
            if unquoted and text.startswith("/*"):
                return True
            if text == "/" and (unquoted or not piece.protected):
                return True
        return False

    def danger(self) -> None:
        script = self.script
        for seg in script.segments:
            command, args = seg.effective()
            texts = [w.text for w in args]
            joined = " ".join(texts)
            line_text = script.line_text(seg.line)
            if command == "rm":
                recursive = any(t.startswith("-") and ("r" in t or "R" in t) for t in texts)
                force = any(t.startswith("-") and "f" in t for t in texts)
                if recursive and force:
                    for word in args:
                        literal = word.text
                        if literal in ("/", "/*", "~", "~/", ".", "..", "*", "/root", "$HOME"):
                            self.add("danger-rm-rf-root", seg.line, line_text, detail=literal)
                        elif word.exps and self._empty_plus_slash(word):
                            self.add("danger-rm-rf-root", seg.line, line_text, detail=word.raw)
                        elif any(e.splittable for e in word.exps) and not self._guarded(word):
                            self.add("danger-rm-rf-var", seg.line, line_text, detail=word.raw)
                    if any(".." in w.text for w in args):
                        self.add("clean-rm-parent", seg.line, line_text)
                if any(w.has_glob for w in args) and not force:
                    self.add("quote-glob-literal", seg.line, line_text)
            if command in ("curl", "wget") and self._pipes_into_shell(seg):
                self.add("danger-curl-pipe-shell", seg.line, line_text)
            raw_head = seg.argv[0].text.rsplit("/", 1)[-1] if seg.argv else ""
            if raw_head == "sudo":
                self.add("danger-sudo", seg.line, line_text)
            if raw_head == "xargs" and "rm" in [w.text for w in seg.argv[1:]] and \
                    not any(w.text in ("-0", "--null") for w in seg.argv[1:]):
                self.add("danger-xargs-rm", seg.line, line_text)
            if command == "eval":
                self.add("danger-eval", seg.line, line_text)
            if command == "chmod":
                if any(t in ("777", "0777", "a+rwx", "ugo+rwx") for t in texts) or \
                        "777" in joined:
                    self.add("danger-chmod-777", seg.line, line_text)
            if command == "dd":
                if any(t.startswith("of=/dev/") for t in texts):
                    self.add("danger-dd-device", seg.line, line_text)
            if command == "pkill" and any(t == "-f" or t.startswith("-f") for t in texts):
                self.add("danger-pkill-self", seg.line, line_text)
            if command == "kill":
                if "-1" in texts or "-9" in texts and "-1" in texts:
                    self.add("danger-kill-minus-one", seg.line, line_text)
            if command == "git":
                if texts[:1] == ["reset"] and "--hard" in texts:
                    self.add("danger-git-reset-hard", seg.line, line_text)
                if texts[:1] == ["clean"] and any(t.startswith("-") and "f" in t for t in texts[1:]):
                    self.add("danger-git-reset-hard", seg.line, line_text)
            if command == "find":
                if "-delete" in texts or ("-exec" in texts and "rm" in texts):
                    self.add("danger-find-delete", seg.line, line_text)
            if command in (".", "source"):
                if any(e.kind in ("cmdsub", "backtick", "procsub") for w in args for e in w.exps) or \
                        any("/dev/stdin" in w.text for w in args):
                    self.add("danger-source-remote", seg.line, line_text)
            for redirect in seg.redirects:
                if redirect.op in (">", ">>") and redirect.target.text in ("$0", "${0}"):
                    self.add("danger-truncate-source", seg.line, line_text)
        if re.search(r":\s*\(\s*\)\s*\{[^}]*:\s*\|\s*:", script.src):
            line = script.src[:script.src.find(":(")].count("\n") + 1
            self.add("danger-fork-bomb", line, script.line_text(line))

    def _pipes_into_shell(self, seg: Segment) -> bool:
        if seg.pipeline_len < 2:
            return False
        for other in self.script.segments:
            if other.pipeline == seg.pipeline and other.pipeline_pos > seg.pipeline_pos:
                if other.command in ("sh", "bash", "zsh", "dash", "ksh", "python", "perl"):
                    return True
        return False

    def _guarded(self, word) -> bool:
        if ":?" in word.raw or any(e.op == ":?" for e in word.exps):
            return True
        # 값이 리터럴 상수로 한 번 정해진 변수는 경로가 고정된다
        names = [e.name for e in word.exps if e.kind == "param"]
        return bool(names) and all(name in self.constants for name in names)

    def flow(self) -> None:
        script = self.script
        warned_pipelines: set[int] = set()
        for seg in script.segments:
            command, args = seg.effective()
            texts = [w.text for w in args]
            line_text = script.line_text(seg.line)
            if seg.pipeline_len > 1 and not self.has_pipefail and seg.pipeline not in warned_pipelines:
                warned_pipelines.add(seg.pipeline)
                self.add("flow-pipe-no-pipefail", seg.line, line_text)
            if command == "cd" and (seg.has_context("if-cond", "while-cond") or
                                    seg.connector_before in ("&&", "||")):
                self.add("flow-cond-errexit", seg.line, line_text)
            if command in ("local", "declare", "typeset"):
                if any(e.kind in ("cmdsub", "backtick") for w in args for e in w.exps):
                    self.add("flow-local-mask", seg.line, line_text)
            if command == "export" and any(e.kind in ("cmdsub", "backtick")
                                           for w in args for e in w.exps):
                self.add("flow-export-mask", seg.line, line_text)
            if command == "read" and "-r" not in texts and "--raw" not in texts:
                self.add("flow-read-no-r", seg.line, line_text)
            if seg.has_context("while-body") and command in STDIN_READERS:
                if not any(r.op in ("<", "<<", "<<<") for r in seg.redirects) and \
                        not (seg.pipeline_pos > 0):
                    self.add("flow-read-eats-stdin", seg.line, line_text)
            if seg.keyword in ("while", "until") and seg.pipeline_pos > 0:
                self.add("flow-pipe-while", seg.line, line_text)
            if command == "cd" and not seg.in_function and \
                    seg.connector_before not in ("&&", "||") and self.has_errexit:
                pass
            if command == "cd" and not self.has_errexit and \
                    seg.connector_before not in ("&&", "||") and \
                    not seg.has_context("if-cond", "while-cond"):
                self.add("flow-cd-unchecked", seg.line, line_text)
            if command == "local" and not seg.in_function:
                self.add("flow-local-toplevel", seg.line, line_text)
            if command == "return" and not seg.in_function:
                self.add("flow-return-toplevel", seg.line, line_text)
            if command in ("[", "test") and any("$?" in w.raw for w in seg.argv):
                self.add("flow-exit-status-check", seg.line, line_text)
                previous = [s for s in script.segments if s.index == seg.index - 1]
                if previous and previous[0].pipeline_len > 1 and not self.has_pipefail:
                    self.add("flow-status-after-pipe", seg.line, line_text)
            if seg.connector_after == "||" and seg.connector_before != "||":
                following = [s for s in script.segments if s.index == seg.index + 1]
                if following and following[0].command == "true":
                    self.add("flow-or-true", seg.line, line_text)
            if seg.keyword == "!":
                self.add("flow-negation", seg.line, line_text)
        for entry in script.set_flags:
            if entry.flag == "errexit" and not entry.on:
                later = [e for e in script.set_flags
                         if e.flag == "errexit" and e.on and e.line > entry.line]
                if not later:
                    self.add("flow-set-plus-e", entry.line, script.line_text(entry.line))
        if self.has_errexit_trap and not self.has_errexit:
            for seg in script.segments:
                if seg.command == "trap" and any("ERR" in w.text for w in seg.argv):
                    self.add("flow-errexit-trapped", seg.line, script.line_text(seg.line))
                    break
        for name, line in self.subshell_assigns.items():
            later = [s for s in script.segments if s.line > line
                     and not s.has_context("subshell") and s.pipeline_len == 1
                     and any(e.kind == "param" and e.name == name
                             for w in s.argv for e in w.exps)]
            if later:
                self.add("flow-subshell-assign", line, script.line_text(line),
                         detail=f"${name}")

    def cleanup(self) -> None:
        script = self.script
        uses_mktemp = bool(self.mktemps) or any(seg.command == "mktemp" for seg in script.segments)
        for seg in script.segments:
            command, args = seg.effective()
            texts = [w.text for w in args]
            line_text = script.line_text(seg.line)
            if command == "mktemp" and not self.has_trap_exit:
                self.add("clean-mktemp-no-trap", seg.line, line_text)
            if any("mktemp" in e.inner for word in _all_words(seg) for e in word.exps
                   if e.kind in ("cmdsub", "backtick")) and not self.has_trap_exit:
                self.add("clean-mktemp-no-trap", seg.line, line_text)
            if any(w.text.startswith("/tmp/") for w in args) and command in (
                    "touch", "mkdir", "tee", "cp", "mv"):
                self.add("clean-fixed-tmp", seg.line, line_text)
            for redirect in seg.redirects:
                if redirect.op in (">", ">>") and redirect.target.text.startswith("/tmp/"):
                    self.add("clean-fixed-tmp", seg.line, line_text)
            if command == "trap":
                if not any(t in ("EXIT", "0") for t in texts):
                    self.add("clean-trap-not-exit", seg.line, line_text)
                first = args[0] if args else None
                if first is not None and first.raw.startswith('"') and \
                        any(e.quoted == DOUBLE for e in first.exps):
                    self.add("clean-trap-quoting", seg.line, line_text)
            if command in ("mkdir", "touch") and not uses_mktemp and not self.has_trap_exit:
                self.add("clean-no-cleanup", seg.line, line_text)
            if command in ("mkdir", "touch", "ln") and any("lock" in w.text.lower() for w in args):
                if not self.has_trap_exit:
                    self.add("clean-lock-no-trap", seg.line, line_text)
            if command == "cd" and seg.in_function and seg.depth == 0:
                self.add("clean-cd-in-function", seg.line, line_text)
        if self.creates_files and not self.has_umask:
            first = self.creates_files[0]
            self.add("clean-umask", first.line, script.line_text(first.line))
        long_jobs = [s for s in script.segments if s.command in ("curl", "wget", "git", "rsync")]
        if long_jobs and uses_mktemp and not any(
                s.command == "trap" and any(t in ("INT", "TERM", "HUP") for t in s.arg_texts)
                for s in script.segments):
            self.add("clean-signal-long-job", long_jobs[0].line,
                     script.line_text(long_jobs[0].line))

    def port(self) -> None:
        script = self.script
        posix_shell = script.is_posix_shell
        for seg in script.segments:
            command, args = seg.effective()
            texts = [w.text for w in args]
            line_text = script.line_text(seg.line)
            raw = seg.raw
            if command in ("mapfile", "readarray"):
                self.add("port-mapfile", seg.line, line_text)
            if re.search(r"\$\{[^}]*(\^\^|,,)", raw):
                self.add("port-case-modify", seg.line, line_text)
            if command in ("declare", "typeset", "local") and "-A" in texts:
                self.add("port-assoc-array", seg.line, line_text)
            for redirect in seg.redirects:
                if redirect.op in ("&>", "&>>"):
                    self.add("port-both-redirect", seg.line, line_text)
            if command == "readlink" and "-f" in texts:
                self.add("port-readlink-f", seg.line, line_text)
            if command == "sed":
                for text in texts:
                    if text == "-i" or (text.startswith("-i") and len(text) == 2):
                        self.add("port-sed-i", seg.line, line_text)
                        break
                    if text.startswith("-i") and text not in ("-i",):
                        break
            if command == "date" and "-d" in texts:
                self.add("port-date-d", seg.line, line_text)
            if command == "stat" and "-c" in texts:
                self.add("port-stat-c", seg.line, line_text)
            if command == "grep" and any(t == "-P" or t.startswith("-P") for t in texts):
                self.add("port-grep-P", seg.line, line_text)
            if seg.argv and seg.argv[0].text.rsplit("/", 1)[-1] == "timeout":
                self.add("port-timeout", seg.line, line_text)
            if posix_shell and any(w.raw == "[[" for w in seg.argv):
                self.add("port-double-bracket-sh", seg.line, line_text)
            if posix_shell and command == "function":
                self.add("port-function-keyword-sh", seg.line, line_text)
            if command == "echo" and "-e" in texts:
                self.add("port-echo-e", seg.line, line_text)
            if command == "sort" and "-V" in texts:
                self.add("port-sort-V", seg.line, line_text)
            if command == "mktemp" and "-t" in texts:
                self.add("port-mktemp-t", seg.line, line_text)
        if posix_shell and re.search(r"^\s*function\s+\w+", script.src, re.MULTILINE):
            line = next(i for i, text in enumerate(script.source_lines, 1)
                        if text.lstrip().startswith("function "))
            self.add("port-function-keyword-sh", line, script.line_text(line))

    def contract(self) -> None:
        script = self.script
        has_usage_text = any(
            any(re.search(r"(usage|usage:|사용법|USAGE)", w.text) for w in seg.argv)
            for seg in script.segments)
        if not self.has_usage and not has_usage_text and not any(
                seg.command in ("usage",) for seg in script.segments):
            self.add("contract-no-help", 1, script.line_text(1) or "(머리글)")
        for seg in script.segments:
            command, args = seg.effective()
            texts = [w.text for w in args]
            line_text = script.line_text(seg.line)
            is_err_stream = any(r.op in (">&", ">") and r.target.text in ("2", "&2")
                                for r in seg.redirects) or any(
                r.op == ">&" and r.target.text.startswith("2") for r in seg.redirects)
            if command in ("echo", "printf", "cat") and any(
                    re.search(r"(usage|사용법|USAGE)", w.text) for w in args) and not is_err_stream:
                self.add("contract-usage-stdout", seg.line, line_text)
            if command in ("sed", "head", "tail", "cat", "grep") and any(
                    w.text in ("$0", "${0}") for w in args):
                self.add("contract-usage-self-read", seg.line, line_text)
            if command in ("echo", "printf") and any(
                    re.search(r"^(error|오류|Error|ERROR|fail|실패)", w.text) for w in args) \
                    and not is_err_stream:
                self.add("contract-errors-stdout", seg.line, line_text)
            if any(ANSI.search(w.raw) for w in seg.argv):
                if not re.search(r"\[ -t 1 \]|\[\[ -t 1 \]\]|-t 1", script.src):
                    self.add("contract-color-always", seg.line, line_text)
            if command == "read" and any(t in ("-p",) for t in texts) and \
                    not any(t in ("-t",) for t in texts):
                self.add("contract-interactive-read", seg.line, line_text)
            if any(w.text.startswith(("/Users/", "/home/")) for w in args):
                self.add("contract-hardcoded-path", seg.line, line_text)
            if any(e.kind == "param" and e.name in ("1", "2") for w in args for e in w.exps) \
                    and not self.has_arg_check:
                self.add("contract-arg-unchecked", seg.line, line_text)
        if (has_usage_text or self.has_usage) and not self.has_exit2:
            self.add("contract-exit2", 1, "(스크립트 전체)")
        if self.has_usage and not self.has_version:
            self.add("contract-version", 1, script.line_text(1) or "(머리글)")
        for seg in script.segments:
            if not any("--help" in word.text or word.text == "-h" for word in seg.argv):
                continue
            code = None
            for following in script.segments[seg.index + 1:seg.index + 6]:
                if following.effective()[0] == "exit":
                    code = (following.arg_texts or ["0"])[0]
                    break
            if code is not None and code != "0":
                self.add("contract-help-no-exit0", seg.line, script.line_text(seg.line),
                         detail=f"도움말 뒤 exit {code}")
            break

    def secret(self) -> None:
        script = self.script
        for seg in script.segments:
            command, args = seg.effective()
            texts = [w.text for w in args]
            line_text = script.line_text(seg.line)
            for name, pattern in TOKEN_PATTERNS:
                if pattern.search(seg.raw):
                    self.add("secret-literal-token", seg.line, line_text, detail=name)
            if command == "curl":
                for position, text in enumerate(texts):
                    if text in ("-u", "--user") and position + 1 < len(texts) and \
                            ":" in texts[position + 1]:
                        self.add("secret-curl-u", seg.line, line_text)
                    if text.startswith("-u") and ":" in text[2:]:
                        self.add("secret-curl-u", seg.line, line_text)
            secret_names = self._word_has_secret_name(seg)
            if secret_names:
                if command in ("echo", "printf"):
                    self.add("secret-echo-secret", seg.line, line_text,
                             detail=", ".join("$" + n for n in secret_names))
                else:
                    self.add("secret-args-secret", seg.line, line_text,
                             detail=", ".join("$" + n for n in secret_names))
            raw_head = seg.argv[0].text.rsplit("/", 1)[-1] if seg.argv else ""
            if raw_head in ("env", "printenv") and len(seg.argv) == 1:
                self.add("secret-env-dump", seg.line, line_text)
            if raw_head == "set" and len(seg.argv) == 1:
                self.add("secret-env-dump", seg.line, line_text)
            if command == "ssh" and "-i" in texts:
                self.add("secret-ssh-keyfile", seg.line, line_text)
            if command == "history":
                self.add("secret-history", seg.line, line_text)
            if re.search(r"https?://[^/\s:@]+:[^/\s@]+@", seg.raw):
                self.add("secret-history", seg.line, line_text)
        if script.has_set("xtrace"):
            for seg in script.segments:
                if self._word_has_secret_name(seg):
                    self.add("secret-x-with-secret", seg.line, script.line_text(seg.line))
                    break

    # ------------------------------------------------------------ argv
    def build_argv(self) -> None:
        for seg in self.script.segments:
            if seg.is_control or not seg.argv:
                continue
            fields, unknown = [], []
            for word in seg.argv:
                prediction = predict(word, self.values)
                if prediction.unknown:
                    unknown.extend(prediction.unknown_names)
                fields.extend(prediction.fields)
            self.audit.argv.append((seg.line, fields, unknown))

    def run(self) -> Audit:
        self.prescan()
        self.mark_double_brackets()
        self.head()
        self.quote()
        self.danger()
        self.flow()
        self.cleanup()
        self.port()
        self.contract()
        self.secret()
        self.build_argv()
        return self.audit


def audit(source: str, path: str = "", values: dict[str, str] | None = None) -> Audit:
    script = parse(source, path)
    return _Auditor(script, values).run()


def audit_file(path: str, values: dict[str, str] | None = None) -> Audit:
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        source = handle.read()
    return audit(source, path, values)
