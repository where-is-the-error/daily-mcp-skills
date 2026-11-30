"""매니페스트 읽기 — package.json · requirements.txt · pyproject.toml."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from dep_guard import manifest as module


class TestPackageJson:
    def test_runtime_and_dev(self):
        manifest = module.read_package_json(json.dumps({
            "dependencies": {"express": "^4.17.20"},
            "devDependencies": {"jest": "^29.0.0"},
        }))
        kinds = {dep.name: dep.kind for dep in manifest.deps}
        assert kinds == {"express": "runtime", "jest": "dev"}

    def test_optional_and_peer(self):
        manifest = module.read_package_json(json.dumps({
            "optionalDependencies": {"fsevents": "^2.3.0"},
            "peerDependencies": {"react": ">=18"},
        }))
        assert {dep.kind for dep in manifest.deps} == {"optional", "peer"}

    def test_project_fields(self):
        manifest = module.read_package_json(json.dumps({
            "name": "app", "license": "MIT", "private": True, "engines": {"node": ">=20"},
        }))
        assert manifest.project_name == "app"
        assert manifest.project_license == "MIT"
        assert manifest.private is True
        assert manifest.node_version == ">=20"

    def test_source_labelled(self):
        manifest = module.read_package_json(json.dumps({"dependencies": {"a": "1"}}), "package.json")
        assert manifest.deps[0].source.endswith("#dependencies")

    def test_invalid_json(self):
        with pytest.raises(module.ManifestError):
            module.read_package_json("{not json")

    def test_top_level_not_object(self):
        with pytest.raises(module.ManifestError):
            module.read_package_json("[]")

    def test_non_string_spec(self):
        manifest = module.read_package_json(json.dumps({"dependencies": {"a": 1.5}}))
        assert manifest.deps[0].spec == "1.5"

    def test_empty(self):
        manifest = module.read_package_json("{}")
        assert manifest.deps == []
        assert manifest.notes

    def test_bundle_not_object(self):
        manifest = module.read_package_json(json.dumps({"dependencies": "x"}))
        assert "dependencies" in manifest.notes[0]


class TestRequirements:
    def test_basic(self):
        manifest = module.read_requirements("requests==2.31.0\nflask>=2.0\n")
        assert [dep.name for dep in manifest.deps] == ["requests", "flask"]
        assert manifest.deps[0].spec == "==2.31.0"

    def test_comment_and_blank(self):
        manifest = module.read_requirements("# 설명\n\nrequests==2.31.0\n")
        assert len(manifest.deps) == 1

    def test_inline_comment(self):
        manifest = module.read_requirements("requests==2.31.0  # 핀 고정\n")
        assert manifest.deps[0].spec == "==2.31.0"

    def test_marker(self):
        manifest = module.read_requirements('tomli==2.0.1 ; python_version < "3.11"\n')
        assert manifest.deps[0].marker == 'python_version < "3.11"'
        assert manifest.deps[0].spec == "==2.0.1"

    def test_extras(self):
        manifest = module.read_requirements("uvicorn[standard]==0.34.0\n")
        assert manifest.deps[0].extras == ("standard",)

    def test_hash_removed(self):
        manifest = module.read_requirements("requests==2.31.0 --hash=sha256:abc\n")
        assert manifest.deps[0].spec == "==2.31.0"

    def test_include_noted(self):
        manifest = module.read_requirements("-r base.txt\n")
        assert manifest.deps == []
        assert "따라가지 않습니다" in manifest.notes[0]

    def test_editable_noted(self):
        manifest = module.read_requirements("-e .\n")
        assert manifest.notes

    def test_index_url_noted(self):
        manifest = module.read_requirements("--index-url https://pypi.org/simple\nflask==2.0\n")
        assert len(manifest.deps) == 1
        assert "인덱스" in manifest.notes[0]

    def test_unparsed_reported(self):
        manifest = module.read_requirements("!!!\n===\n")
        assert manifest.notes

    def test_line_numbers(self):
        manifest = module.read_requirements("# x\n\nflask==2.0\n")
        assert manifest.deps[0].line == 3


class TestPyproject:
    TEXT = """
[project]
name = "svc"
version = "0.1.0"
license = { text = "MIT" }
requires-python = ">=3.11"
dependencies = ["fastapi==0.115.6", "httpx>=0.28"]

[project.optional-dependencies]
dev = ["pytest==8.0.0"]
"""

    def test_pep621(self):
        manifest = module.read_pyproject(self.TEXT)
        names = {dep.name: dep.kind for dep in manifest.deps}
        assert names["fastapi"] == "runtime"
        assert names["pytest"] == "optional"

    def test_project_fields(self):
        manifest = module.read_pyproject(self.TEXT)
        assert manifest.project_name == "svc"
        assert manifest.project_license == "MIT"
        assert manifest.python_version == ">=3.11"

    def test_marker_in_dependency(self):
        manifest = module.read_pyproject(
            "[project]\nname='x'\ndependencies = [\"tomli==2.0.1; python_version < '3.11'\"]\n")
        assert manifest.deps[0].marker == "python_version < '3.11'"

    def test_dependency_groups(self):
        text = "[dependency-groups]\ntest = [\"pytest==8.0.0\"]\n"
        manifest = module.read_pyproject(text)
        assert manifest.deps[0].kind == "group"

    def test_poetry(self):
        text = """
[tool.poetry]
name = "x"
[tool.poetry.dependencies]
python = "^3.11"
requests = "^2.31.0"
"""
        manifest = module.read_pyproject(text)
        assert manifest.python_version == "^3.11"
        assert manifest.deps[0].name == "requests"

    def test_invalid_toml(self):
        with pytest.raises(module.ManifestError):
            module.read_pyproject("[project\nname=")

    def test_empty(self):
        manifest = module.read_pyproject("[project]\nname='x'\n")
        assert manifest.notes


class TestDetect:
    def test_package_json(self, tmp_path: Path):
        path = tmp_path / "package.json"
        path.write_text(json.dumps({"dependencies": {"a": "^1.0.0"}}))
        assert module.detect(path).ecosystem == "npm"

    def test_requirements(self, tmp_path: Path):
        path = tmp_path / "requirements.txt"
        path.write_text("a==1.0\n")
        assert module.detect(path).ecosystem == "pypi"

    def test_pyproject(self, tmp_path: Path):
        path = tmp_path / "pyproject.toml"
        path.write_text("[project]\nname='x'\ndependencies=[]\n")
        assert module.detect(path).ecosystem == "pypi"

    def test_unknown_name(self, tmp_path: Path):
        path = tmp_path / "Pipfile"
        path.write_text("")
        with pytest.raises(module.ManifestError):
            module.detect(path)

    def test_lockfile_sibling(self, tmp_path: Path):
        (tmp_path / "package-lock.json").write_text("{}")
        path = tmp_path / "package.json"
        path.write_text(json.dumps({"dependencies": {"a": "^1"}}))
        assert module.detect(path).has_lockfile is True

    def test_no_lockfile(self, tmp_path: Path):
        path = tmp_path / "package.json"
        path.write_text(json.dumps({"dependencies": {"a": "^1"}}))
        assert module.detect(path).has_lockfile is False

    def test_pinned_requirements_counts_as_lock(self, tmp_path: Path):
        path = tmp_path / "requirements.txt"
        path.write_text("a==1.0\nb==2.0\n")
        assert module.detect(path).has_lockfile is True

    def test_ranged_requirements_not_lock(self, tmp_path: Path):
        path = tmp_path / "requirements.txt"
        path.write_text("a==1.0\nb>=2.0\n")
        assert module.detect(path).has_lockfile is False

    def test_inline_text_has_no_lock(self, tmp_path: Path):
        assert module.detect("package.json", json.dumps({"dependencies": {}})).has_lockfile is False


class TestHelpers:
    def test_duplicate_groups(self):
        from dep_guard.models import Dependency, Manifest

        manifest = Manifest(ecosystem="npm", deps=[
            Dependency(name="a", ecosystem="npm", spec="^1", kind="runtime"),
            Dependency(name="a", ecosystem="npm", spec="^2", kind="dev"),
            Dependency(name="b", ecosystem="npm", spec="^1", kind="runtime"),
        ])
        groups = module.duplicate_groups(manifest)
        assert list(groups) == ["a"]
        assert len(groups["a"]) == 2

    def test_pypi_canonical_names(self):
        from dep_guard.models import canonical_name

        assert canonical_name("PyYAML", "pypi") == "pyyaml"
        assert canonical_name("zope.interface", "pypi") == "zope-interface"

    def test_npm_names_not_case_folded_beyond_lower(self):
        from dep_guard.models import canonical_name

        assert canonical_name("React", "npm") == "react"
