"""빌드 컨텍스트 — `docker build .` 이 도커 데몬으로 '무엇을 보내는가'.

.dockerignore 의 뜻을 직접 구현한다 (Docker 문서의 규칙 그대로):
  · `*` 는 `/` 를 넘지 않는다. `**` 는 디렉터리를 몇 개든 넘는다.
  · 패턴에 `/` 가 없어도 부모 디렉터리 이름과 맞으면 아래 전체가 걸린다.
  · `!` 로 시작하면 다시 포함. **마지막으로 맞은 줄**이 이긴다.
  · 걸린 디렉터리는 안쪽을 걷지 않는다 (안쪽 예외가 되살리지 못한다).
  · `Dockerfile` 과 `.dockerignore` 는 빼도 보내진다.
"""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path, PurePosixPath

from .model import Context, ContextEntry, GuardError
from . import secrets as secretsmod

MAX_HASH_BYTES = 256 * 1024
# 컨텍스트에 있으면 이미지까지 따라갈 수 있는 이름들
SECRET_NAMES = [
    (re.compile(r"(^|/)\.env($|\.(?!example|sample|template))"), "환경변수 파일"),
    (re.compile(r"(^|/)\.env\.(local|production|prod|dev|development|staging)$"), "환경변수 파일"),
    (re.compile(r"(^|/)id_(rsa|dsa|ecdsa|ed25519)(\.pub)?$"), "SSH 키"),
    (re.compile(r"\.(pem|key|p12|pfx|jks|keystore|kdbx)$"), "키·인증서"),
    (re.compile(r"(^|/)\.(npmrc|pypirc|netrc|git-credentials|htpasswd)$"), "자격 증명 파일"),
    (re.compile(r"(^|/)\.aws/"), "AWS 자격 증명"),
    (re.compile(r"(^|/)\.ssh/"), "SSH 설정"),
    (re.compile(r"(^|/)\.docker/config\.json$"), "레지스트리 로그인"),
    (re.compile(r"(^|/)(credentials|service-account)[\w.-]*\.json$"), "서비스 계정 키"),
    (re.compile(r"(^|/)\.terraform/(terraform\.tfstate|credentials)"), "Terraform 상태·키"),
    (re.compile(r"(^|/)\.git-credentials$"), "git 자격 증명"),
]
NOISE_DIRS = {
    ".git", "node_modules", "__pycache__", ".venv", "venv", "env", ".mypy_cache",
    ".pytest_cache", ".ruff_cache", ".idea", ".vscode", ".next", ".nuxt", ".cache",
    "dist", "build", "target", ".terraform", ".gradle", ".tox", ".DS_Store",
    "coverage", ".nyc_output", ".parcel-cache",
}


def pattern_to_regex(pattern: str) -> re.Pattern[str]:
    """Docker(.gitignore 계열) 패턴 하나 → 정규식. 경로 구분자는 `/` 뿐이다."""
    out: list[str] = []
    index = 0
    text = pattern
    while index < len(text):
        char = text[index]
        if char == "*":
            if text[index:index + 2] == "**":
                index += 2
                if text[index:index + 1] == "/":
                    index += 1
                    out.append("(?:.*/)?")
                else:
                    out.append(".*")
                continue
            out.append("[^/]*")
        elif char == "?":
            out.append("[^/]")
        elif char == "[":
            end = text.find("]", index + 1)
            if end == -1:
                out.append(re.escape(char))
            else:
                body = text[index + 1:end]
                if body.startswith("^") or body.startswith("!"):
                    body = "^" + body[1:]
                out.append("[" + body.replace("\\", "\\\\") + "]")
                index = end
        else:
            out.append(re.escape(char))
        index += 1
    return re.compile("^" + "".join(out) + "$")


def clean_pattern(line: str) -> tuple[str, bool] | None:
    """한 줄 → (정규화된 패턴, 제외 여부). 주석·빈 줄은 None."""
    text = line.strip()
    if not text or text.startswith("#"):
        return None
    negate = text.startswith("!")
    if negate:
        text = text[1:].strip()
    text = text.replace("\\", "/")
    text = re.sub(r"/{2,}", "/", text)
    text = text.lstrip("/")
    text = text.rstrip("/")
    if text.startswith("./"):
        text = text[2:]
    if text in {"", "."}:
        return None
    return text, not negate


def parse_patterns(text: str) -> list[tuple[str, bool]]:
    out: list[tuple[str, bool]] = []
    for line in text.splitlines():
        parsed = clean_pattern(line)
        if parsed:
            out.append(parsed)
    return out


class Matcher:
    """패턴 목록 — 마지막으로 맞은 줄이 이긴다. 부모 디렉터리 이름도 본다."""

    def __init__(self, patterns: list[tuple[str, bool]]):
        self.patterns = [(pattern_to_regex(name), excluded, name) for name, excluded in patterns]

    def match(self, path: str, is_dir: bool = False) -> tuple[bool, str]:
        """(제외되는가, 마지막으로 맞은 패턴)."""
        candidates = [path]
        parts = path.split("/")
        for index in range(len(parts) - 1, 0, -1):
            candidates.append("/".join(parts[:index]))
        result = (False, "")
        for regex, excluded, name in self.patterns:
            for candidate in candidates:
                if regex.match(candidate):
                    result = (excluded, name)
                    break
        return result


def _file_size(entry: os.DirEntry[str]) -> int:
    try:
        info = entry.stat(follow_symlinks=False)
    except OSError:
        return 0
    if stat.S_ISLNK(info.st_mode):
        try:
            return len(os.readlink(entry.path))
        except OSError:
            return 0
    return info.st_size


def _read_head(path: Path, limit: int = MAX_HASH_BYTES) -> str | None:
    try:
        if path.stat().st_size > limit:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def scan_context(root: str | Path, dockerfile: str = "Dockerfile",
                 max_entries: int = 200_000) -> Context:
    base = Path(root)
    if not base.exists():
        raise GuardError(f"{base} 가 없습니다")
    if base.is_file():
        base = base.parent
    ctx = Context(path=str(base), root=base, dockerfile_name=dockerfile)
    ignore_path = base / ".dockerignore"
    if ignore_path.is_file():
        ctx.ignore_file = str(ignore_path)
        ctx.patterns, ctx.ignore_parsed = _read_ignore(ignore_path)
    matcher = Matcher(ctx.ignore_parsed)
    count = 0
    stack: list[tuple[Path, str]] = [(base, "")]
    while stack:
        folder, prefix = stack.pop()
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name)
        except OSError:
            continue
        for entry in entries:
            path = f"{prefix}{entry.name}"
            count += 1
            if count > max_entries:
                ctx.notes.append(f"{max_entries}개를 넘어 나머지는 세지 않았습니다")
                stack.clear()
                break
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
                is_link = entry.is_symlink()
            except OSError:
                is_dir = is_link = False
            excluded, by = matcher.match(path, is_dir)
            always = path in {dockerfile, ".dockerignore"} and prefix == ""
            item = ContextEntry(
                path=path,
                size=0 if is_dir else _file_size(entry),
                mode=entry.stat(follow_symlinks=False).st_mode if not is_link else 0,
                is_dir=is_dir,
                is_link=is_link,
                link_target=os.readlink(entry.path) if is_link else "",
                excluded=excluded and not always,
                excluded_by=by if excluded and not always else "",
                sent_by_default=always,
            )
            ctx.entries.append(item)
            if is_dir:
                if excluded and not always:
                    _mark_children(ctx, path)
                else:
                    stack.append((Path(entry.path), path + "/"))
    ctx.notes.append(f"파일 {sum(1 for e in ctx.entries if not e.is_dir)}개 · "
                     f"디렉터리 {sum(1 for e in ctx.entries if e.is_dir)}개를 셌습니다")
    return ctx


def _mark_children(ctx: Context, folder: str) -> None:
    """걷지 않은 디렉터리 안쪽은 '걸린 채로' 표시만 한다 (Docker 처럼 안쪽을 안 걷는다)."""
    ctx.notes.append(f"'{folder}' 는 걸려서 안쪽을 걷지 않았습니다")


def _read_ignore(path: Path) -> tuple[list[str], list[tuple[str, bool]]]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return [], []
    parsed = parse_patterns(text)
    return [name for name, _ in parsed], parsed


# ── 비밀·잡동사니가 컨텍스트로 나가는가 ────────────────────────────────
CONTENT_CHECK = {".npmrc", ".pypirc", ".netrc", ".git-credentials", ".htpasswd"}
# 공개 CA 인증서는 비밀이 아니다
PUBLIC_CERT_NAME = re.compile(
    r"(?i)(^|/)(ca-certificates\.crt|cacert\.pem|cert\.pem|ca-bundle\.crt|tls-ca-bundle\.pem)$"
    r"|(^|/)(etc/ssl/certs|usr/share/ca-certificates|etc/ca-certificates|usr/local/share/ca-certificates)/"
)
CONTENT_MARK = re.compile(r"(?i)(_auth|token|password|passwd|secret|login|machine\s|identity\s)")


def secret_entries(ctx: Context) -> list[tuple[ContextEntry, str]]:
    """이름이 비밀 같은 파일 — (항목, 종류). 제외된 것은 빼고.

    `.npmrc`·`.netrc` 처럼 이름만으로는 알 수 없는 것은 내용까지 본다
    (`ignore-scripts=true` 만 든 .npmrc 는 비밀이 아니다).
    """
    out: list[tuple[ContextEntry, str]] = []
    for item in ctx.sent:
        label = secret_label(ctx, item)
        if label:
            out.append((item, label))
    return out


def secret_label(ctx: Context, item: ContextEntry) -> str:
    """이 항목이 비밀 이름 파일이면 종류, 아니면 빈 글자."""
    if item.is_dir:
        return ""
    if PUBLIC_CERT_NAME.search(item.path):
        return ""
    for regex, label in SECRET_NAMES:
        if not regex.search(item.path):
            continue
        name = PurePosixPath(item.path).name
        if PurePosixPath(item.path).suffix in {".pem", ".key"}:
            text = _read_head(ctx.root / item.path, limit=4096) or ""
            if not text or ("BEGIN CERTIFICATE" in text and "PRIVATE KEY" not in text):
                return ""      # 공개 인증서 (심볼릭 링크 포함)
        if name in CONTENT_CHECK:
            text = _read_head(ctx.root / item.path)
            if text is None or not CONTENT_MARK.search(text):
                return ""
        return label
    return ""


def secret_values(ctx: Context) -> list[secretsmod.SecretHit]:
    """내용 안에 박힌 비밀 — 작은 글자 파일만 읽는다."""
    hits: list[secretsmod.SecretHit] = []
    for item in ctx.sent:
        if item.is_dir or item.size > MAX_HASH_BYTES:
            continue
        text = _read_head(ctx.root / item.path)
        if text is None:
            continue
        for hit in secretsmod.scan_text(text, where=item.path):
            hits.append(hit)
    return hits


def noise_entries(ctx: Context) -> list[ContextEntry]:
    out = []
    for item in ctx.sent:
        parts = item.path.split("/")
        if any(part in NOISE_DIRS for part in parts):
            out.append(item)
        elif item.path.endswith((".DS_Store", "Thumbs.db")) or item.path.endswith(".pyc"):
            out.append(item)
    return out


def total_sent_bytes(ctx: Context) -> int:
    return sum(item.size for item in ctx.sent if not item.is_dir)


def suggest_patterns(ctx: ComponentLike) -> list[str]:
    """지금 컨텍스트에 실제로 걸리는 것만 골라 .dockerignore 후보를 만든다.

    중첩 폴더까지 잡으려면 `**/` 를 붙인다 — Docker 에서 `*.env` 는 루트만 잡는다.
    """
    sent = [item for item in ctx.sent if not item.is_dir]
    suggested: list[str] = []

    def add(pattern: str) -> None:
        if pattern not in suggested:
            suggested.append(pattern)

    for item, _ in secret_entries(ctx):
        name = PurePosixPath(item.path).name
        suffix = PurePosixPath(item.path).suffix
        if name.startswith(".env"):
            add("**/.env*")
        elif name in {"id_rsa", "id_dsa", "id_ecdsa", "id_ed25519"}:
            add(f"**/{name}")
        elif suffix in {".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".kdbx"}:
            add(f"**/*{suffix}")
        elif item.path.startswith((".aws/", ".ssh/")):
            add(item.path.split("/")[0] + "/")
            add(f"**/{item.path.split('/')[0]}")
        elif suffix == ".json":
            add(f"**/{name}")
        else:
            add(f"**/{name}")
    for item in noise_entries(ctx):
        parts = item.path.split("/")
        for part in parts:
            if part in NOISE_DIRS:
                add(f"**/{part}")
    if any(item.path.startswith(".git/") for item in sent):
        add(".git/")
    if any(item.path.endswith(".log") for item in sent):
        add("**/*.log")
    if any(item.path.endswith((".tmp", ".pyc", ".pyo")) for item in sent):
        add("**/*.pyc")
    return suggested


def measure_with(ctx: Context, patterns: list[str]) -> dict[str, int]:
    """후보 패턴을 적용하면 무엇이 얼마나 줄어드는지 — 파일을 보내 보지 않고 센다."""
    matcher = Matcher(parse_patterns("\n".join(patterns)))
    kept_files = kept_bytes = dropped_files = dropped_bytes = 0
    secrets_left = 0
    for item in ctx.sent:
        if item.is_dir:
            continue
        excluded, _ = matcher.match(item.path) if not item.sent_by_default else (False, "")
        if excluded:
            dropped_files += 1
            dropped_bytes += item.size
        else:
            kept_files += 1
            kept_bytes += item.size
            if secret_label(ctx, item):
                secrets_left += 1
    return {
        "files_before": sum(1 for e in ctx.sent if not e.is_dir),
        "bytes_before": total_sent_bytes(ctx),
        "files_after": kept_files,
        "bytes_after": kept_bytes,
        "dropped_files": dropped_files,
        "dropped_bytes": dropped_bytes,
        "secrets_left": secrets_left,
    }


class ComponentLike:
    """타입 힌트용 — Context 와 같은 모양이면 된다."""
    sent: list[ContextEntry]
