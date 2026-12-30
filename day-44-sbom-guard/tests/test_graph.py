"""의존성 그래프 분석 — 끊긴 참조·순환·닿지 않음·별칭 해석."""

from __future__ import annotations

from sbom_guard.graph import analyze, is_bom_link

KNOWN = {"app": [], "a": ["pkg:npm/a@1.0"], "b": ["pkg:npm/b@1.0"], "c": ["pkg:npm/c@1.0"]}


def test_clean_graph():
    deps = [{"ref": "app", "dependsOn": ["a", "b"]}, {"ref": "a", "dependsOn": ["c"]},
            {"ref": "b", "dependsOn": []}, {"ref": "c", "dependsOn": []}]
    rep = analyze(KNOWN, deps, "app")
    assert not rep.cycles and not rep.dangling and not rep.unlisted and not rep.unreachable
    assert rep.max_depth == 2 and not rep.root_missing


def test_dangling_and_alias():
    deps = [{"ref": "app", "dependsOn": ["a", "pkg:npm/b@1.0", "ghost"]},
            {"ref": "a", "dependsOn": []}, {"ref": "b", "dependsOn": []}, {"ref": "c", "dependsOn": []}]
    rep = analyze(KNOWN, deps, "app")
    assert rep.dangling == [(0, "app", "ghost")]
    assert rep.dangling_alias == [(0, "app", "pkg:npm/b@1.0", "b")]


def test_unknown_ref_and_alias_ref():
    deps = [{"ref": "app", "dependsOn": []}, {"ref": "pkg:npm/a@1.0", "dependsOn": []},
            {"ref": "nope", "dependsOn": []}]
    rep = analyze(KNOWN, deps, "app")
    assert rep.alias_refs == [(1, "pkg:npm/a@1.0", "pkg:npm/a@1.0", "a")]
    assert rep.unknown_refs == [(2, "nope")]


def test_self_loop_and_cycle():
    deps = [{"ref": "app", "dependsOn": ["a"]}, {"ref": "a", "dependsOn": ["a", "b"]},
            {"ref": "b", "dependsOn": ["c"]}, {"ref": "c", "dependsOn": ["a"]}]
    rep = analyze(KNOWN, deps, "app")
    assert rep.self_loops == ["a"]
    assert len(rep.cycles) == 1
    cyc = rep.cycles[0]
    assert cyc[0] == cyc[-1] and len(cyc) == 4


def test_duplicate_edge_and_entry():
    deps = [{"ref": "app", "dependsOn": ["a", "a"]}, {"ref": "a", "dependsOn": []},
            {"ref": "a", "dependsOn": ["b"]}, {"ref": "b", "dependsOn": []},
            {"ref": "c", "dependsOn": []}]
    rep = analyze(KNOWN, deps, "app")
    assert rep.duplicate_edges == [("app", "a")]
    assert rep.duplicate_entries == ["a"]


def test_unlisted_and_unreachable():
    deps = [{"ref": "app", "dependsOn": ["a"]}, {"ref": "a", "dependsOn": []},
            {"ref": "island", "dependsOn": []}]
    known = {**KNOWN, "island": []}
    rep = analyze(known, deps, "app")
    assert set(rep.unlisted) == {"b", "c"}
    assert "island" in rep.unreachable and "b" in rep.unreachable


def test_root_missing():
    deps = [{"ref": "a", "dependsOn": []}, {"ref": "b", "dependsOn": []}, {"ref": "c", "dependsOn": []}]
    rep = analyze(KNOWN, deps, "app")
    assert rep.root_missing is True


def test_provides_unknown():
    deps = [{"ref": "app", "dependsOn": ["a"], "provides": ["x"]}, {"ref": "a", "dependsOn": []}]
    rep = analyze(KNOWN, deps, "app")
    assert rep.provides_unknown == [("app", "x")]


def test_missing_ref_entry():
    rep = analyze(KNOWN, [{"dependsOn": []}], "app")
    assert rep.missing_ref_entries == [0]


def test_bom_link_skipped():
    deps = [{"ref": "app", "dependsOn": ["urn:cdx:3e671687-395b-41f5-a30f-a58921a69b79/1#x"]}]
    rep = analyze(KNOWN, deps, "app")
    assert not rep.dangling
    assert is_bom_link("urn:cdx:x/1#y")
