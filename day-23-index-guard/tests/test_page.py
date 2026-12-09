"""HTML — canonical·meta robots·제목·JSON-LD 블록."""

from __future__ import annotations

import pytest

from index_guard.page import collect_entities, flatten, load_pages, parse_page


def doc(head: str, body: str = "<h1>x</h1>") -> str:
    return f"<!DOCTYPE html><html><head>{head}</head><body>{body}</body></html>"


def test_canonical_collected():
    page = parse_page(doc('<link rel="canonical" href="https://e.com/a">'))
    assert page.canonicals == ["https://e.com/a"]


def test_multiple_canonicals_collected():
    page = parse_page(doc('<link rel="canonical" href="https://e.com/a">'
                          '<link rel="canonical" href="https://e.com/b">'))
    assert len(page.canonicals) == 2


def test_rel_list_with_canonical():
    page = parse_page(doc('<link rel="alternate canonical" href="https://e.com/a">'))
    assert page.canonicals == ["https://e.com/a"]


def test_meta_robots_collected():
    page = parse_page(doc('<meta name="robots" content="noindex, nofollow">'))
    assert page.meta_robots == ["noindex, nofollow"]
    assert page.noindex() is True


def test_googlebot_meta_counts():
    page = parse_page(doc('<meta name="googlebot" content="noindex">'))
    assert page.noindex() is True


def test_none_token_means_noindex():
    page = parse_page(doc('<meta name="robots" content="none">'))
    assert page.noindex() is True
    # `none` 은 noindex + nofollow 를 함께 뜻한다 — 판정 쪽에서 둘 다로 읽는다.
    assert page.robots_tokens() == {"none"}


def test_semicolon_separated_tokens():
    page = parse_page(doc('<meta name="robots" content="noindex;nofollow">'))
    assert page.robots_tokens() == {"noindex", "nofollow"}


def test_title_entities_decoded():
    page = parse_page(doc("<title>A &amp; B</title>"))
    assert page.title == "A & B"


def test_description_collected():
    page = parse_page(doc('<meta name="description" content="요약">'))
    assert page.description == "요약"


def test_og_url_sets_page_url():
    page = parse_page(doc('<meta property="og:url" content="https://e.com/x">'), "pages/y.html")
    assert page.url == "https://e.com/x"


def test_relative_og_url_ignored():
    page = parse_page(doc('<meta property="og:url" content="/x">'), "pages/y.html", "h.com")
    assert page.url == "https://h.com/y"


def test_page_url_derived_from_path():
    page = parse_page(doc(""), "pages/entry/a.html", "h.com")
    assert page.url == "https://h.com/entry/a"


def test_canonical_does_not_replace_page_url():
    page = parse_page(doc('<link rel="canonical" href="https://e.com/other">'), "pages/a.html", "h.com")
    assert page.url == "https://h.com/a"
    assert page.canonical == "https://e.com/other"


def test_jsonld_block_collected():
    page = parse_page(doc('<script type="application/ld+json">{"@type":"Thing"}</script>'))
    assert page.ld_blocks == ['{"@type":"Thing"}']
    assert page.entities[0]["@type"] == "Thing"


def test_multiple_jsonld_blocks():
    page = parse_page(doc('<script type="application/ld+json">{"@type":"A"}</script>'
                          '<script type="application/ld+json">{"@type":"B"}</script>'))
    assert [e["@type"] for e in page.entities] == ["A", "B"]


def test_broken_jsonld_reports_error():
    page = parse_page(doc('<script type="application/ld+json">{"@type": }</script>'))
    assert page.ld_errors and page.entities == []


def test_script_without_type_ignored():
    page = parse_page(doc('<script>var x = 1;</script>'))
    assert page.ld_blocks == []


def test_jsonld_with_html_entity_stays_raw():
    page = parse_page(doc('<script type="application/ld+json">{"@type":"A","headline":"x &mdash; y"}</script>'))
    assert "&mdash;" in page.entities[0]["headline"]


def test_graph_flattened():
    payload = {"@context": "https://schema.org", "@graph": [{"@type": "A"}, {"@type": "B"}]}
    assert len(flatten(payload)) == 2


def test_nested_graph_in_list():
    payload = [{"@graph": [{"@type": "A"}]}, {"@type": "B"}]
    assert len(flatten(payload)) == 2


def test_flatten_skips_typeless():
    assert flatten({"name": "no type"}) == []


def test_flatten_handles_plain_values():
    assert flatten("text") == [] and flatten(5) == []


def test_flatten_depth_limit():
    node: dict = {"@type": "A"}
    for _ in range(10):
        node = {"@graph": [node]}
    assert flatten(node) == []


def test_collect_entities_reports_each_bad_block():
    entities, errors = collect_entities(['{"@type":"A"}', '{"broken":}'])
    assert len(entities) == 1 and len(errors) == 1


def test_load_pages_reads_folder(tmp_path):
    folder = tmp_path / "pages"
    folder.mkdir()
    (folder / "a.html").write_text(doc('<link rel="canonical" href="https://e.com/a">'), encoding="utf-8")
    pages = load_pages(tmp_path, "e.com")
    assert len(pages) == 1 and pages[0].url == "https://e.com/a"


def test_load_pages_missing_folder(tmp_path):
    assert load_pages(tmp_path, "e.com") == []


@pytest.mark.parametrize("name,content", [
    ("a.htm", "<html><title>x</title></html>"),
    ("a.html", "<html><title>x</title></html>"),
])
def test_load_pages_extension(name, content, tmp_path):
    folder = tmp_path / "pages"
    folder.mkdir()
    (folder / name).write_text(content, encoding="utf-8")
    assert len(load_pages(tmp_path, "e.com")) == 1


def test_max_snippet_token_split():
    page = parse_page(doc('<meta name="robots" content="max-snippet:-1, max-image-preview:large">'))
    assert "max-snippet:-1" in page.robots_tokens()
    assert "max-image-preview:large" in page.robots_tokens()
