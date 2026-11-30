"""스냅샷 저장소 — 파일 하나로 왕복하고, 이름을 정규화한다."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import adv, pkg, ver
from dep_guard.store import Store, from_dict, to_dict


class TestRoundTrip:
    def test_save_and_load(self, store):
        meta = pkg(versions=[ver("1.0.0"), ver("1.1.0")])
        store.save(meta)
        loaded = store.load("npm", "widget")
        assert loaded is not None
        assert loaded.name == "widget"
        assert [item.version for item in loaded.versions] == ["1.0.0", "1.1.0"]

    def test_advisories_survive(self, store):
        meta = pkg(versions=[ver("1.0.0", advisories=[adv(severity="HIGH", fixed="1.0.1")])])
        store.save(meta)
        loaded = store.load("npm", "widget")
        advisory = loaded.versions[0].advisories[0]
        assert advisory.id == "GHSA-aaaa-bbbb-cccc"
        assert advisory.fixed == "1.0.1"
        assert advisory.severity == "HIGH"

    def test_coverage_flag_survives(self, store):
        meta = pkg(versions=[ver("1.0.0", checked=False)])
        store.save(meta)
        assert store.load("npm", "widget").versions[0].advisory_checked is False

    def test_install_scripts_survive(self, store):
        meta = pkg(versions=[ver("1.0.0", scripts={"postinstall": "node x.js"})])
        store.save(meta)
        assert store.load("npm", "widget").versions[0].install_scripts == {"postinstall": "node x.js"}

    def test_downloads_survive(self, store):
        store.save(pkg(downloads=1234))
        assert store.load("npm", "widget").downloads_last_month == 1234

    def test_notes_survive(self, store):
        store.save(pkg(notes=["통째로 unpublish 된 적이 있습니다"]))
        assert store.load("npm", "widget").notes

    def test_to_dict_from_dict_identity(self):
        meta = pkg(versions=[ver("1.0.0", advisories=[adv()])])
        restored = from_dict(to_dict(meta))
        assert to_dict(restored) == to_dict(meta)


class TestPaths:
    def test_npm_path(self, store):
        assert store.path_for("npm", "Express") == store.root / "npm" / "express.json"

    def test_pypi_normalizes(self, store):
        assert store.path_for("pypi", "PyYAML") == store.root / "pypi" / "pyyaml.json"

    def test_scoped_package_is_safe(self, store):
        path = store.path_for("npm", "@types/node")
        assert path.name.endswith(".json")
        assert "/" not in path.name

    def test_env_root(self, monkeypatch, tmp_path):
        monkeypatch.setenv("DEP_GUARD_DATA", str(tmp_path / "x"))
        assert Store().root == tmp_path / "x"

    def test_explicit_root_wins(self, tmp_path):
        assert Store(tmp_path / "y").root == tmp_path / "y"


class TestQueries:
    def test_missing_returns_none(self, store):
        assert store.load("npm", "nothing") is None

    def test_exists(self, store):
        store.save(pkg())
        assert store.exists("npm", "widget") is True
        assert store.exists("npm", "other") is False

    def test_names_sorted(self, store):
        store.save(pkg(name="b"))
        store.save(pkg(name="a"))
        assert store.names("npm") == ["a", "b"]

    def test_stats(self, store):
        store.save(pkg(name="a"))
        store.save(pkg(name="b", ecosystem="pypi"))
        assert store.stats() == {"npm": 1, "pypi": 1}

    def test_missing_list(self, store):
        store.save(pkg(name="a"))
        assert store.missing("npm", ["a", "b"]) == ["b"]

    def test_corrupt_file_returns_none(self, store):
        path = store.path_for("npm", "broken")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{not json")
        assert store.load("npm", "broken") is None

    def test_unknown_ecosystem_raises(self, store):
        with pytest.raises(ValueError):
            store.path_for("maven", "x")


class TestCommittedSnapshots:
    """저장소에 들어 있는 실제 스냅샷이 읽히는지 (오프라인)."""

    def test_real_snapshots_load(self):
        store = Store(Path(__file__).resolve().parent.parent / "data" / "packages")
        names = store.names("npm")
        assert "express" in names
        express = store.load("npm", "express")
        assert express.versions
        assert express.fetched_at.startswith("20")

    def test_real_snapshot_has_sources(self):
        store = Store(Path(__file__).resolve().parent.parent / "data" / "packages")
        meta = store.load("pypi", "urllib3")
        assert "pypi.org" in meta.sources
        assert any(item.advisories for item in meta.versions)
