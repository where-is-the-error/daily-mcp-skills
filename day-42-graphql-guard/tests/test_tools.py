"""tools/ — corpus probe and graphql-core cross-check helpers."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from helpers import CLEAN_QUERY_SDL, EXAMPLES, ROOT

pytest.importorskip("graphql")

spec = importlib.util.spec_from_file_location("crosscheck", ROOT / "tools" / "crosscheck.py")
crosscheck = importlib.util.module_from_spec(spec)
spec.loader.exec_module(crosscheck)

spec2 = importlib.util.spec_from_file_location("corpus_probe", ROOT / "tools" / "corpus_probe.py")
corpus_probe = importlib.util.module_from_spec(spec2)
spec2.loader.exec_module(corpus_probe)


def make_corpus(tmp_path: Path) -> Path:
    corpus = tmp_path / "corpus"
    (corpus / "schemas").mkdir(parents=True)
    (corpus / "operations" / "gitlab").mkdir(parents=True)
    (corpus / "schemas" / "small.graphql").write_text(CLEAN_QUERY_SDL)
    (corpus / "schemas" / "broken.graphql").write_text("type {")
    (corpus / "schemas" / "gitlab.graphql").write_text(CLEAN_QUERY_SDL)
    (corpus / "operations" / "gitlab" / "a.graphql").write_text("query Q { me { id } }")
    (corpus / "operations" / "gitlab" / "b.graphql").write_text("query Bad { me { nope } }")
    return corpus


def test_probe_schema_and_operation_bundle(tmp_path):
    corpus = make_corpus(tmp_path)
    s = corpus_probe.probe_schema(corpus / "schemas" / "small.graphql")
    assert s["parse_ok"] and s["types"] >= 10 and s["fields"] > 10
    assert s["structural_issues"] == 0 and s["block"] == 0
    bad = corpus_probe.probe_schema(corpus / "schemas" / "broken.graphql")
    assert bad["parse_ok"] is False and "error" in bad
    ops = corpus_probe.probe_operation_bundle(corpus / "schemas" / "gitlab.graphql",
                                              sorted((corpus / "operations" / "gitlab").glob("*.graphql")))
    assert ops["files"] == 2 and ops["parsed"] == 2 and ops["operations"] == 2
    assert ops["counts"]["block"] >= 1
    assert ops["depth_median"] == 2


def test_run_probe_writes_report(tmp_path):
    corpus = make_corpus(tmp_path)
    out = tmp_path / "report.json"
    report = corpus_probe.run_probe(corpus, out)
    assert out.is_file()
    assert report["schema_files"] == 3
    assert "operations_gitlab" in report
    assert any(s["name"] == "small.graphql" for s in report["schemas_other"] + report["schemas_main"])
    assert report["schema_parse_failures"][0]["name"] == "broken.graphql"


def test_crosscheck_schema_counts_match_on_examples_after():
    sdl = (EXAMPLES / "after" / "schema.graphql").read_text()
    from graphql_guard.parser import parse_document
    from graphql_guard.schema import build_schema
    ours = build_schema([("schema.graphql", parse_document(sdl))])
    result = crosscheck.compare_schema_counts(ours, sdl)
    assert result["match"] is True


def test_crosscheck_operations_on_examples_after():
    sdl = (EXAMPLES / "after" / "schema.graphql").read_text()
    from graphql import build_schema as gql_build
    from graphql_guard.parser import parse_document
    from graphql_guard.schema import build_schema
    ours = build_schema([("schema.graphql", parse_document(sdl))])
    gql = gql_build(sdl)
    files = sorted((EXAMPLES / "after" / "operations").glob("*.graphql"))
    result = crosscheck.compare_operations(ours, gql, files)
    assert result["files"] == 7 and result["validation_agree"] == 7 and result["validation_disagree"] == 0


def test_crosscheck_sdl_parse_agreement(tmp_path):
    good = tmp_path / "good.graphql"
    bad = tmp_path / "bad.graphql"
    good.write_text("type Query { a: Int }")
    bad.write_text("type {")
    result = crosscheck.compare_sdl_parse([good, bad])
    assert result["agree"] == 2 and result["diff"] == 0


def test_corpus_probe_on_real_corpus_if_present(tmp_path):
    corpus = Path("/workspace/.tmp-day42/corpus/collected")
    if not (corpus / "schemas" / "github.graphql").is_file():
        pytest.skip("공개 코퍼스가 이 환경에 없습니다 (저장소에 넣지 않음)")
    report = corpus_probe.run_probe(corpus, tmp_path / "r.json")
    main = {s["name"]: s for s in report["schemas_main"]}
    assert main["github.graphql"]["types"] == 1869
    assert main["gitlab.graphql"]["fields"] == 21504
    ops = report["operations_gitlab"]
    assert ops["files"] == 1216 and ops["parsed"] == 1215
    assert ops["introspection_ops"] == 2
