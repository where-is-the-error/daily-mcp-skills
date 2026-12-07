"""소스 코드가 환경변수를 '어떻게' 읽는지 훑는다.

정규식 기반이다 — 컴파일러가 아니다. 그래서 못 보는 자리(동적 키, 라이브러리 내부)를
'없다'고 하지 않고, 별도 note 로 남겨 보고서에 한계로 적는다.
"""

from __future__ import annotations

import re
from pathlib import Path

from .model import CodeNote, Usage

SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", ".venv", "venv", "env", "dist", "build",
    "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", "vendor", "target",
    "coverage", ".next", ".nuxt", "site-packages", ".idea", ".gradle", "Pods",
}
LANG_BY_SUFFIX = {
    ".py": "python",
    ".js": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    ".ts": "typescript", ".tsx": "typescript", ".jsx": "javascript",
    ".go": "go",
    ".rb": "ruby",
    ".php": "php",
    ".sh": "shell", ".bash": "shell", ".zsh": "shell",
    ".yml": "yaml", ".yaml": "yaml",
}
MAX_BYTES = 512 * 1024

KEY = r"[A-Za-z_][A-Za-z0-9_]*"
Q = r"[\"']"
DEFAULT = r"(?:\s*,\s*(?P<default>[^)\n]*))?"

PATTERNS: list[tuple[str, re.Pattern]] = [
    ("python", re.compile(rf"os\.(?:environ\.get|getenv)\(\s*{Q}(?P<key>{KEY}){Q}{DEFAULT}")),
    ("python", re.compile(rf"\benviron\.get\(\s*{Q}(?P<key>{KEY}){Q}{DEFAULT}")),
    ("python", re.compile(rf"os\.environ\[\s*{Q}(?P<key>{KEY}){Q}\s*\]")),
    ("python", re.compile(rf"\benviron\[\s*{Q}(?P<key>{KEY}){Q}\s*\]")),
    ("python", re.compile(rf"os\.environ\.setdefault\(\s*{Q}(?P<key>{KEY}){Q}{DEFAULT}")),
    ("javascript", re.compile(rf"process\.env\.(?P<key>{KEY})")),
    ("javascript", re.compile(rf"(?:process|import\.meta)\.env\[\s*{Q}(?P<key>{KEY}){Q}\s*\]")),
    ("javascript", re.compile(rf"import\.meta\.env\.(?P<key>{KEY})")),
    ("go", re.compile(rf"os\.(?:Getenv|LookupEnv)\(\s*\"(?P<key>{KEY})\"")),
    ("ruby", re.compile(rf"ENV(?:\[|\.fetch\()\s*{Q}(?P<key>{KEY}){Q}")),
    ("php", re.compile(rf"getenv\(\s*{Q}(?P<key>{KEY}){Q}")),
]

SHELL_RE = re.compile(rf"\$\{{(?P<key>{KEY})(?::?[-?](?P<default>[^}}]*))?\}}|\$(?P<bare>{KEY})")
DOCKERFILE_RE = re.compile(rf"^\s*(?P<kw>ENV|ARG)\s+(?P<key>{KEY})(?:=(?P<value>.*))?$")
COMPOSE_VAR_RE = re.compile(rf"\$\{{(?P<key>{KEY})(?::?[-?](?P<default>[^}}]*))?\}}")

DUMP_PATTERNS = [
    ("python", re.compile(r"(?:print|log(?:ger)?\.\w+|pprint\.pprint)\(\s*(?:dict\()?os\.environ(?:\.items\(\))?")),
    ("javascript", re.compile(r"(?:console\.(?:log|dir)|JSON\.stringify)\(\s*(?:process\.env|{\s*\.\.\.process\.env)")),
    ("shell", re.compile(r"^\s*(?:printenv|env)\s*$")),
]
DYNAMIC_PATTERNS = [
    ("python", re.compile(rf"(?:os\.(?:environ\.get|getenv)|environ\.get)\(\s*f{Q}")),
    ("python", re.compile(r"os\.environ\[\s*(?![\"'])[A-Za-z_]")),
    ("javascript", re.compile(r"process\.env\[\s*(?![\"'])[A-Za-z_]")),
]
LITERAL_RE = re.compile(
    rf"^\s*(?:var|let|const|final|static\s+final|self\.)?\s*"
    rf"(?P<name>[A-Za-z_][A-Za-z0-9_]*(?:key|secret|token|password|passwd|pwd|credential)[A-Za-z0-9_]*)"
    rf"\s*(?::\s*str\s*)?=\s*{Q}(?P<value>[^\"'\n]{{8,}}){Q}",
    re.I,
)


def language_of(path: Path) -> str:
    if path.name.lower().startswith("dockerfile") or path.name.lower().endswith(".dockerfile"):
        return "dockerfile"
    return LANG_BY_SUFFIX.get(path.suffix.lower(), "")


def scan_source(path: Path, rel: str, max_bytes: int = MAX_BYTES) -> tuple[list[Usage], list[CodeNote]]:
    lang = language_of(path)
    if not lang or lang not in {"python", "javascript", "typescript", "go", "ruby", "php", "shell"}:
        return [], []
    try:
        if path.stat().st_size > max_bytes:
            return [], []
        data = path.read_bytes()
    except OSError:
        return [], []
    if b"\x00" in data[:4096]:
        return [], []
    text = data.decode("utf-8", errors="replace")

    usages: list[Usage] = []
    notes: list[CodeNote] = []
    # 셸 스크립트의 지역 변수는 환경변수가 아니다 — 대입된 이름은 export 일 때만 센다
    assigned: set[str] = set()
    exported: set[str] = set()
    if lang == "shell":
        for line in text.splitlines():
            for m in re.finditer(r"^\s*(?P<export>export\s+)?(?P<key>" + KEY + r")=", line):
                assigned.add(m.group("key"))
                if m.group("export"):
                    exported.add(m.group("key"))
    patterns = [p for l, p in PATTERNS if l == lang or (lang == "typescript" and l == "javascript")]
    for lineno, line in enumerate(text.splitlines(), 1):
        if len(line) > 4000:
            continue
        stripped = line.strip()
        if stripped.startswith("#") and lang in {"python", "ruby", "shell"}:
            continue
        if stripped.startswith("//") and lang in {"javascript", "typescript", "go", "php"}:
            continue
        scope = "top" if _is_top_level(line, lang) == "top" else "function"
        for pat in patterns:
            for m in pat.finditer(line):
                key = m.group("key")
                default = _clean_default(m.groupdict().get("default"))
                access = "hard" if "[" in m.group(0) and "get(" not in m.group(0) else "default"
                usages.append(Usage(key=key, path=rel, line=lineno, language=lang,
                                    access=access, default=default, scope=scope,
                                    snippet=stripped[:160]))
        if lang == "shell":
            for m in SHELL_RE.finditer(line):
                key = m.group("key") or m.group("bare")
                if not key or key in {"HOME", "PATH", "PWD", "USER", "SHELL", "IFS"}:
                    continue
                if key in assigned and key not in exported:
                    continue
                usages.append(Usage(key=key, path=rel, line=lineno, language=lang,
                                    access="default", default=_clean_default(m.group("default")),
                                    scope="top", snippet=stripped[:160]))
        if lang == "shell" and re.search(r"echo\s+\"?\$\{?(" + KEY + r")", line):
            m = re.search(r"echo\s+\"?\$\{?(" + KEY + r")", line)
            notes.append(CodeNote(kind="echo", path=rel, line=lineno, language=lang,
                                  key=m.group(1), snippet=stripped[:160]))
        for l, pat in DUMP_PATTERNS:
            if l == lang and pat.search(line):
                notes.append(CodeNote(kind="dump", path=rel, line=lineno, language=lang,
                                      snippet=stripped[:160]))
        for l, pat in DYNAMIC_PATTERNS:
            if (l == lang or (lang == "typescript" and l == "javascript")) and pat.search(line):
                notes.append(CodeNote(kind="dynamic", path=rel, line=lineno, language=lang,
                                      snippet=stripped[:160]))
        if lang in {"python", "javascript", "typescript", "ruby", "php", "go"}:
            m = LITERAL_RE.match(line)
            if m:
                notes.append(CodeNote(kind="literal", path=rel, line=lineno, language=lang,
                                      key=m.group("name"), value=m.group("value"),
                                      snippet=stripped[:160]))

    # 같은 자리에서 두 패턴이 겹치면 하나만 남긴다 (os.environ.get 이 두 번 세지지 않게)
    seen = set()
    unique = []
    for u in usages:
        sig = (u.key, u.line, u.access)
        if sig in seen:
            continue
        seen.add(sig)
        unique.append(u)
    return unique, notes


def _is_top_level(line: str, lang: str) -> str:
    if not line or line[0] in " \t":
        return "function"
    if lang == "python" and re.match(r"(def |class |async def )", line):
        return "function"
    return "top"


def _clean_default(raw: str | None) -> str | None:
    if raw is None:
        return None
    v = raw.strip().rstrip(",)").strip()
    if not v:
        return None
    if len(v) >= 2 and v[0] in "\"'" and v[-1] == v[0]:
        return v[1:-1]
    if re.fullmatch(r"-?\d+(?:\.\d+)?|True|False|None|true|false|null|nil", v):
        return v
    return "<식>"


def iter_source_files(root: Path):
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if language_of(path):
            yield path
