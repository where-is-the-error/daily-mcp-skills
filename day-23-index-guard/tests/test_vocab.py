"""schema.org 어휘 — 공식 배포본을 제대로 읽었는가."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from index_guard.vocab import DATA, Vocabulary, load_vocab, plain_type

PAYLOAD = {
    "source": "test",
    "types": {
        "Thing": {"supers": [], "supersededBy": None, "comment": ""},
        "CreativeWork": {"supers": ["Thing"], "supersededBy": None, "comment": ""},
        "Article": {"supers": ["CreativeWork"], "supersededBy": None, "comment": ""},
        "BlogPosting": {"supers": ["Article"], "supersededBy": None, "comment": ""},
        "Code": {"supers": ["CreativeWork"], "supersededBy": "SoftwareSourceCode", "comment": ""},
        "SoftwareSourceCode": {"supers": ["CreativeWork"], "supersededBy": None, "comment": ""},
    },
    "properties": {
        "name": {"domains": ["Thing"], "ranges": ["Text"], "supersededBy": None, "comment": ""},
        "headline": {"domains": ["Article"], "ranges": ["Text"], "supersededBy": None, "comment": ""},
        "author": {"domains": ["CreativeWork"], "ranges": ["Person"], "supersededBy": None, "comment": ""},
        "producer": {"domains": ["CreativeWork"], "ranges": ["Person"], "supersededBy": "author", "comment": ""},
        "recipeIngredient": {"domains": ["Recipe"], "ranges": ["Text"], "supersededBy": None, "comment": ""},
    },
}


@pytest.fixture()
def small():
    return Vocabulary(PAYLOAD)


def test_plain_type_prefixes():
    assert plain_type("schema:Article") == "Article"
    assert plain_type("https://schema.org/Article") == "Article"
    assert plain_type("http://schema.org/Article") == "Article"
    assert plain_type("Article") == "Article"


def test_real_vocabulary_counts(vocab):
    stats = vocab.stats()
    assert stats["types"] == 932
    assert stats["properties"] == 1538


def test_real_vocabulary_has_known_types(vocab):
    for name in ("Article", "BlogPosting", "Product", "BreadcrumbList", "FAQPage", "Recipe"):
        assert vocab.has_type(name), name


def test_real_vocabulary_unknown_type(vocab):
    assert vocab.has_type("BlogPostng") is False


def test_data_file_exists():
    payload = json.loads(Path(DATA).read_text(encoding="utf-8"))
    assert payload["types"] and payload["properties"]


def test_load_vocab_cached():
    assert load_vocab() is load_vocab()


def test_ancestors_walk_chain(small):
    assert small.ancestors("BlogPosting") == ["Article", "CreativeWork", "Thing"]


def test_chain_includes_self(small):
    assert small.chain("Article")[0] == "Article"


def test_ancestors_of_root_empty(small):
    assert small.ancestors("Thing") == []


def test_superseded_by(small):
    assert small.superseded_by("Code") == "SoftwareSourceCode"
    assert small.superseded_by("Article") is None


def test_children(small):
    assert "Article" in small.children("CreativeWork")


def test_properties_for_type_includes_inherited(small):
    assert small.properties_for("BlogPosting") == ["author", "headline", "name", "producer"]


def test_defined_on_follows_chain(small):
    assert small.defined_on("BlogPosting", "headline") is True
    assert small.defined_on("Thing", "headline") is False


def test_defined_on_unknown_property(small):
    assert small.defined_on("Article", "recipeIngredient") is False


def test_property_supersede(small):
    assert small.property_superseded_by("producer") == "author"


def test_suggest_type_typo(small):
    assert "Article" in small.suggest_type("Artcle")


def test_suggest_property_typo(small):
    assert "headline" in small.suggest_property("hedline", "BlogPosting")


def test_suggest_property_falls_back_to_all(small):
    assert small.suggest_property("auther", "Recipe")


def test_real_suggest_real_vocabulary(vocab):
    assert "headline" in vocab.suggest_property("haedline", "Article")


def test_ranges(small):
    assert small.ranges("author") == ["Person"]


def test_property_comment(small):
    assert small.property_comment("author") == ""


def test_real_blogposting_properties(vocab):
    props = vocab.properties_for("BlogPosting")
    for name in ("headline", "datePublished", "author", "image", "articleBody"):
        assert name in props


def test_real_deprecated_type(vocab):
    assert vocab.superseded_by("Code") == "SoftwareSourceCode"


def test_real_thing_covers_name(vocab):
    assert vocab.defined_on("Product", "name") is True


def test_real_recipe_only_property(vocab):
    assert vocab.defined_on("Product", "recipeIngredient") is False
