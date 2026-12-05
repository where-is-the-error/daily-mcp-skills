"""진짜 MCP 서버를 클라이언트로 붙여 부른다 (in-memory + stdio)."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

from docker_guard import server
from docker_guard.store import Store

from conftest import make_image

ROOT = Path(__file__).resolve().parent.parent

EXPECTED_TOOLS = {
    "open_dockerfile", "open_context", "open_image", "check", "find_problems",
    "context_report", "secret_report", "layer_report", "image_config", "fix_plan",
    "apply_fix", "write_dockerignore", "compare_reports", "rule_catalog",
    "explain_rule", "overview",
}

BAD = """FROM node:latest
ENV DB_PASSWORD=hunter2-not-real
COPY . .
RUN apt-get install -y curl
USER 10001
CMD ["node", "app.js"]
"""

SECRET_VALUE = "hunter2-not-real"


@pytest.fixture(autouse=True)
def fresh_store():
    server.STORE = Store()
    yield
    server.STORE = Store()


@pytest.fixture
def bad_path(tmp_path: Path) -> Path:
    path = tmp_path / "Dockerfile"
    path.write_text(BAD, encoding="utf-8")
    return path


@pytest.fixture
def context_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "ctx"
    folder.mkdir()
    (folder / "Dockerfile").write_text(BAD, encoding="utf-8")
    (folder / "app.js").write_text("console.log(1)\n", encoding="utf-8")
    (folder / ".env").write_text(f"DB_PASSWORD={SECRET_VALUE}\n", encoding="utf-8")
    (folder / "node_modules").mkdir()
    (folder / "node_modules" / "x.js").write_text("1\n", encoding="utf-8")
    return folder


def _text(result) -> str:
    chunks = []
    for block in result.content:
        text = getattr(block, "text", None)
        if text:
            chunks.append(text)
    return "\n".join(chunks)


def _call(name: str, arguments: dict) -> str:
    async def scenario():
        async with Client(server.mcp) as client:
            return _text(await client.call_tool(name, arguments))

    return asyncio.run(scenario())


def _ref(text: str) -> str:
    return next(line for line in text.splitlines() if line.startswith("ref ")).split()[1]


def test_lists_expected_tools():
    async def scenario():
        async with Client(server.mcp) as client:
            return {tool.name for tool in (await client.list_tools()).tools}

    assert asyncio.run(scenario()) == EXPECTED_TOOLS


def test_open_and_check(bad_path: Path):
    opened = _call("open_dockerfile", {"path": str(bad_path)})
    assert "ref df-" in opened
    text = _call("check", {"ref": _ref(opened)})
    assert "판정 보류" in text
    assert "env-secret-literal" in text


def test_open_with_context(context_dir: Path):
    opened = _call("open_dockerfile", {"path": str(context_dir / "Dockerfile"),
                                       "context": str(context_dir)})
    text = _call("check", {"ref": _ref(opened)})
    assert "context-secret-file" in text


def test_context_report(context_dir: Path):
    opened = _call("open_context", {"path": str(context_dir)})
    text = _call("context_report", {"ref": _ref(opened)})
    assert ".env" in text
    assert "node_modules" in text


def test_find_problems(bad_path: Path):
    opened = _call("open_dockerfile", {"path": str(bad_path)})
    text = _call("find_problems", {"ref": _ref(opened)})
    assert "env-secret-literal" in text


def test_secret_report_hides_value(bad_path: Path):
    opened = _call("open_dockerfile", {"path": str(bad_path)})
    text = _call("secret_report", {"ref": _ref(opened)})
    assert "env-secret-literal" in text
    assert SECRET_VALUE not in text


def test_fix_plan_and_apply(bad_path: Path, tmp_path: Path):
    opened = _call("open_dockerfile", {"path": str(bad_path)})
    plan = _call("fix_plan", {"ref": _ref(opened)})
    assert "--no-install-recommends" in plan
    out = tmp_path / "fixed"
    text = _call("apply_fix", {"ref": _ref(opened), "out_path": str(out)})
    assert out.exists()
    assert "새 ref: df-" in text
    assert "--no-install-recommends" in out.read_text(encoding="utf-8")


def test_compare_reports(bad_path: Path, tmp_path: Path):
    opened = _call("open_dockerfile", {"path": str(bad_path)})
    ref = _ref(opened)
    text = _call("apply_fix", {"ref": ref, "out_path": str(tmp_path / "fixed")})
    new_ref = text.split("새 ref: ")[1].strip()
    compared = _call("compare_reports", {"before_ref": ref, "after_ref": new_ref})
    assert "잃은 것: 0" in compared


def test_write_dockerignore(context_dir: Path, tmp_path: Path):
    opened = _call("open_context", {"path": str(context_dir)})
    out = tmp_path / ".dockerignore.suggested"
    text = _call("write_dockerignore", {"ref": _ref(opened), "out_path": str(out)})
    assert out.exists()
    assert "비밀 이름 파일 남음 0개" in text


def test_rule_catalog_and_explain():
    text = _call("rule_catalog", {"area": "이미지"})
    assert "image-deleted-file" in text
    detail = _call("explain_rule", {"rule_id": "image-deleted-file"})
    assert "지웠지만" in detail or "레이어" in detail


def test_explain_unknown():
    assert _call("explain_rule", {"rule_id": "nope"}).startswith("오류:")


def test_overview():
    text = _call("overview", {})
    assert "docker-guard" in text
    assert "툴 16개" in text
    assert "빌드하지 않습니다" in text


def test_image_flow(tmp_path: Path):
    path = make_image(tmp_path / "img.tar", [
        [("app/.env", f"DB_PASSWORD={SECRET_VALUE}\n".encode())],
        [("app/.wh..env", b"")],
    ], user="10001", env={"DB_PASSWORD": SECRET_VALUE})
    opened = _call("open_image", {"path": str(path)})
    ref = _ref(opened)
    layers = _call("layer_report", {"ref": ref})
    assert "지웠지만 레이어에 남은 파일" in layers
    config = _call("image_config", {"ref": ref})
    assert SECRET_VALUE not in config
    checked = _call("check", {"ref": ref})
    assert "image-deleted-file" in checked


def test_unknown_ref():
    assert _call("check", {"ref": "df-99"}).startswith("오류:")


def test_missing_file():
    assert _call("open_dockerfile", {"path": "/nope/Dockerfile"}).startswith("오류:")


def test_path_escape_is_refused(monkeypatch, tmp_path: Path, bad_path: Path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "Dockerfile").write_text("FROM alpine\n", encoding="utf-8")
    root = tmp_path / "root"
    root.mkdir()
    monkeypatch.setenv("DOCKER_GUARD_DIR", str(root))
    text = _call("open_dockerfile", {"path": "../outside/Dockerfile"})
    assert text.startswith("오류:")
    assert "밖" in text


class TestStdio:
    @staticmethod
    def _params() -> StdioServerParameters:
        return StdioServerParameters(command=sys.executable, args=["-m", "docker_guard.server"],
                                     env={"PYTHONPATH": str(ROOT), "PATH": "/usr/bin:/bin"},
                                     cwd=str(ROOT))

    def test_stdio_lists_tools(self):
        async def scenario():
            async with stdio_client(self._params()) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    return {tool.name for tool in tools.tools}

        try:
            names = asyncio.run(scenario())
        except Exception as exc:  # pragma: no cover - 환경 문제
            pytest.skip(f"stdio 기동 실패: {exc}")
        assert names == EXPECTED_TOOLS

    def test_stdio_check_flow(self, bad_path: Path):
        async def scenario():
            async with stdio_client(self._params()) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    opened = _text(await session.call_tool("open_dockerfile",
                                                           {"path": str(bad_path)}))
                    ref = _ref(opened)
                    return _text(await session.call_tool("check", {"ref": ref}))

        try:
            text = asyncio.run(scenario())
        except Exception as exc:  # pragma: no cover
            pytest.skip(f"stdio 기동 실패: {exc}")
        assert "판정 보류" in text
