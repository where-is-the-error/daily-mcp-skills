"""JSON-LD 검사 — 어휘 판정과 Google 필수 칸."""

from __future__ import annotations

import json

import pytest

from index_guard.entities import (block_context_problems, entity_types, page_problems,
                                  validate_entity)
from index_guard.page import Page


def codes(entity: dict, vocab) -> list[str]:
    return [p.code for p in validate_entity(entity, vocab)]


ARTICLE = {
    "@context": "https://schema.org",
    "@type": "BlogPosting",
    "headline": "제목",
    "image": "https://e.com/i.png",
    "datePublished": "2026-12-09T09:30:00+09:00",
    "author": {"@type": "Person", "name": "김병권"},
}


def test_complete_article_is_clean(vocab):
    assert codes(ARTICLE, vocab) == []


def test_unknown_type(vocab):
    entity = dict(ARTICLE, **{"@type": "BlogPostng"})
    found = codes(entity, vocab)
    assert "jsonld-unknown-type" in found


def test_unknown_type_suggests_close_name(vocab):
    problem = [p for p in validate_entity({"@type": "BlogPostng", "headline": "x"}, vocab)
               if p.code == "jsonld-unknown-type"][0]
    assert "BlogPosting" in problem.detail


def test_deprecated_type(vocab):
    entity = {"@context": "https://schema.org", "@type": "Code", "name": "x", "codeSampleType": "y"}
    assert "jsonld-deprecated-type" in codes(entity, vocab)


def test_no_type(vocab):
    assert codes({"name": "x"}, vocab) == ["jsonld-no-type"]


def test_unknown_property_suggestion(vocab):
    entity = dict(ARTICLE, hedline="오타")
    problem = [p for p in validate_entity(entity, vocab) if p.code == "jsonld-unknown-property"][0]
    assert "headline" in problem.detail


def test_property_not_for_type(vocab):
    entity = dict(ARTICLE, recipeIngredient=["밀가루"])
    assert "jsonld-property-not-for-type" in codes(entity, vocab)


def test_deprecated_property(vocab):
    entity = {"@context": "https://schema.org", "@type": "Event",
              "attendees": {"@type": "Person", "name": "x"}, "name": "y",
              "startDate": "2026-12-09", "location": {"@type": "Place", "name": "홀"}}
    assert "jsonld-deprecated-property" in codes(entity, vocab)


def test_required_missing_reports_each_field(vocab):
    entity = {"@context": "https://schema.org", "@type": "BlogPosting", "headline": "제목"}
    problem = [p for p in validate_entity(entity, vocab) if p.code == "jsonld-required-missing"][0]
    assert "image" in problem.detail and "author" in problem.detail


def test_blank_string_counts_as_missing(vocab):
    entity = dict(ARTICLE, image="   ")
    assert "jsonld-required-missing" in codes(entity, vocab)


def test_empty_list_counts_as_missing(vocab):
    entity = dict(ARTICLE, author=[])
    assert "jsonld-required-missing" in codes(entity, vocab)


def test_product_requires_one_of(vocab):
    entity = {"@context": "https://schema.org", "@type": "Product",
              "name": "물감", "image": "https://e.com/p.jpg"}
    assert "jsonld-required-one-of" in codes(entity, vocab)


def test_product_with_offer_is_clean(vocab):
    entity = {"@context": "https://schema.org", "@type": "Product", "name": "물감",
              "image": "https://e.com/p.jpg",
              "offers": {"@type": "Offer", "price": "12000", "priceCurrency": "KRW"}}
    assert codes(entity, vocab) == []


def test_breadcrumb_required(vocab):
    entity = {"@context": "https://schema.org", "@type": "BreadcrumbList"}
    assert "jsonld-required-missing" in codes(entity, vocab)


@pytest.mark.parametrize("type_name,field", [
    ("Recipe", "recipeInstructions"),
    ("VideoObject", "thumbnailUrl"),
    ("Event", "location"),
    ("JobPosting", "hiringOrganization"),
    ("HowTo", "step"),
    ("Review", "reviewRating"),
])
def test_required_table(type_name, field, vocab):
    problem = [p for p in validate_entity({"@type": type_name}, vocab)
               if p.code == "jsonld-required-missing"][0]
    assert field in problem.detail


def test_iso_date_variants_accepted(vocab):
    for value in ("2026-12-09", "2026-12-09T10:00", "2026-12-09T10:00:00Z",
                  "2026-12-09T10:00:00.123+09:00"):
        entity = dict(ARTICLE, datePublished=value)
        assert "jsonld-date-format" not in codes(entity, vocab), value


@pytest.mark.parametrize("value", ["2026.12.09", "12/09/2026", "2026년 12월 9일"])
def test_bad_date_flagged(value, vocab):
    assert "jsonld-date-format" in codes(dict(ARTICLE, datePublished=value), vocab)


def test_relative_image_flagged(vocab):
    assert "jsonld-url-not-absolute" in codes(dict(ARTICLE, image="/i.png"), vocab)


def test_relative_url_flagged(vocab):
    assert "jsonld-url-not-absolute" in codes(dict(ARTICLE, url="/entry/x"), vocab)


def test_sameas_relative(vocab):
    entity = dict(ARTICLE, sameAs=["@me"])
    assert "jsonld-sameas-relative" in codes(entity, vocab)


def test_price_not_number(vocab):
    entity = {"@type": "Product", "name": "물감", "image": "https://e.com/p.jpg",
              "offers": {"@type": "Offer", "price": "12,000원", "priceCurrency": "KRW"}}
    assert "jsonld-price-not-number" in codes(entity, vocab)


def test_price_number_string_ok(vocab):
    entity = {"@type": "Product", "name": "물감", "image": "https://e.com/p.jpg",
              "offers": {"@type": "Offer", "price": "12000", "priceCurrency": "KRW"}}
    assert "jsonld-price-not-number" not in codes(entity, vocab)


def test_currency_missing(vocab):
    entity = {"@type": "Product", "name": "물감", "image": "https://e.com/p.jpg",
              "offers": {"@type": "Offer", "price": "12000"}}
    assert "jsonld-currency-missing" in codes(entity, vocab)


def test_availability_should_be_url(vocab):
    entity = {"@type": "Product", "name": "물감", "image": "https://e.com/p.jpg",
              "offers": {"@type": "Offer", "price": "1", "priceCurrency": "KRW",
                         "availability": "InStock"}}
    assert "jsonld-availability-format" in codes(entity, vocab)


def test_availability_url_ok(vocab):
    entity = {"@type": "Product", "name": "물감", "image": "https://e.com/p.jpg",
              "offers": {"@type": "Offer", "price": "1", "priceCurrency": "KRW",
                         "availability": "https://schema.org/InStock"}}
    assert "jsonld-availability-format" not in codes(entity, vocab)


def test_nested_typeless(vocab):
    entity = dict(ARTICLE, publisher={"name": "블로그"})
    assert "jsonld-nested-typeless" in codes(entity, vocab)


def test_nested_with_id_is_not_typeless(vocab):
    entity = dict(ARTICLE, publisher={"@id": "https://e.com/#org"})
    assert "jsonld-nested-typeless" not in codes(entity, vocab)


def test_nested_in_list_checked(vocab):
    entity = {"@type": "FAQPage", "mainEntity": [{"name": "질문"}]}
    assert "jsonld-nested-typeless" in codes(entity, vocab)


def test_html_entity_in_text(vocab):
    assert "jsonld-html-entity" in codes(dict(ARTICLE, headline="가 &mdash; 나"), vocab)


def test_html_tag_in_text(vocab):
    assert "jsonld-html-tag" in codes(dict(ARTICLE, headline="<b>가</b>"), vocab)


def test_null_value_info(vocab):
    assert "jsonld-null-value" in codes(dict(ARTICLE, description=None), vocab)


def test_context_http_info(vocab):
    problems = block_context_problems({"@context": "http://schema.org", "@type": "Thing"}, vocab)
    assert [p.code for p in problems] == ["jsonld-http-context"]


def test_context_missing(vocab):
    problems = block_context_problems({"@type": "Thing"}, vocab)
    assert [p.code for p in problems] == ["jsonld-no-context"]


def test_context_foreign(vocab):
    problems = block_context_problems({"@context": "https://ogp.me", "@type": "Thing"}, vocab)
    assert [p.code for p in problems] == ["jsonld-foreign-context"]


def test_context_graph_recurses(vocab):
    payload = {"@context": "https://schema.org", "@graph": [{"@type": "Thing"}]}
    assert block_context_problems(payload, vocab) == []


def test_context_list_of_blocks(vocab):
    payload = [{"@type": "Thing"}, {"@context": "https://schema.org", "@type": "Thing"}]
    assert [p.code for p in block_context_problems(payload, vocab)] == ["jsonld-no-context"]


def make_page(entities: list[dict], url: str = "https://e.com/a") -> Page:
    blocks = [json.dumps(e, ensure_ascii=False) for e in entities]
    page = Page(rel="pages/a.html", path="pages/a.html", url=url, ld_blocks=blocks,
                entities=entities, canonicals=[url])
    return page


def test_orphan_id_reference(vocab):
    entity = dict(ARTICLE, publisher={"@id": "https://e.com/#org", "name": "블로그"})
    entity["publisher"] = {"@id": "https://e.com/#org"}
    page = make_page([entity])
    assert "jsonld-id-orphan" in [p.code for p in page_problems(page, vocab)]


def test_self_id_reference_is_fine(vocab):
    entity = dict(ARTICLE, mainEntityOfPage={"@id": "https://e.com/a"})
    page = make_page([entity])
    assert "jsonld-id-orphan" not in [p.code for p in page_problems(page, vocab)]


def test_id_conflict(vocab):
    first = dict(ARTICLE, **{"@id": "https://e.com/#a", "headline": "가"})
    second = dict(ARTICLE, **{"@id": "https://e.com/#a", "headline": "나"})
    page = make_page([first, second])
    assert "jsonld-id-conflict" in [p.code for p in page_problems(page, vocab)]


def test_page_problems_includes_block_context(vocab):
    page = make_page([{"@type": "Thing", "name": "x"}])
    assert "jsonld-no-context" in [p.code for p in page_problems(page, vocab)]


def test_entity_types_unique(vocab):
    page = make_page([{"@type": "Article"}, {"@type": ["Article", "Thing"]}])
    assert entity_types(page) == ["Article", "Thing"]


def test_plain_type_in_entity(vocab):
    entity = dict(ARTICLE, **{"@type": "schema:BlogPosting"})
    assert "jsonld-unknown-type" not in codes(entity, vocab)


def test_image_object_nested(vocab):
    entity = dict(ARTICLE, image={"@type": "ImageObject", "url": "https://e.com/i.png"})
    assert codes(entity, vocab) == []


def test_nested_null_value(vocab):
    entity = dict(ARTICLE, author={"@type": "Person", "name": "김", "logo": None})
    assert "jsonld-null-value" in codes(entity, vocab)


def test_size_with_unit_flagged(vocab):
    entity = dict(ARTICLE, image={"@type": "ImageObject", "url": "https://e.com/i.png",
                                  "width": "800px", "height": "600px"})
    found = codes(entity, vocab)
    assert found.count("jsonld-size-not-number") == 2


def test_size_as_number_ok(vocab):
    entity = dict(ARTICLE, image={"@type": "ImageObject", "url": "https://e.com/i.png",
                                  "width": 1200, "height": 675})
    assert codes(entity, vocab) == []
