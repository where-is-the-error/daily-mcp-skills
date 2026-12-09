"""사이트맵 — urlset·인덱스·gzip·깨진 파일·한도."""

from __future__ import annotations

import gzip

import pytest

from index_guard.sitemap import MAX_BYTES, load_sitemaps, parse_sitemap

URLSET = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://e.com/a</loc><lastmod>2026-12-09</lastmod></url>
  <url><loc>https://e.com/b</loc><lastmod>2026-12-09T10:00:00+09:00</lastmod>
       <changefreq>daily</changefreq><priority>0.8</priority></url>
</urlset>
"""

INDEX = """<?xml version="1.0" encoding="UTF-8"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <sitemap><loc>https://e.com/sitemap-posts.xml</loc></sitemap>
  <sitemap><loc>https://e.com/sitemap-missing.xml</loc></sitemap>
</sitemapindex>
"""


def test_parse_urlset_kind():
    doc = parse_sitemap(URLSET)
    assert doc.kind == "urlset" and len(doc.entries) == 2


def test_parse_entry_fields():
    doc = parse_sitemap(URLSET)
    first, second = doc.entries
    assert first.loc == "https://e.com/a"
    assert first.raw_lastmod == "2026-12-09"
    assert first.lastmod_issue is None
    assert second.changefreq == "daily" and second.priority == "0.8"


def test_parse_index_children():
    doc = parse_sitemap(INDEX)
    assert doc.kind == "sitemapindex"
    assert [c.loc for c in doc.children] == ["https://e.com/sitemap-posts.xml",
                                            "https://e.com/sitemap-missing.xml"]
    assert all(c.loaded is False for c in doc.children)


def test_html_is_detected():
    doc = parse_sitemap("<!DOCTYPE html><html><body>404</body></html>")
    assert doc.kind == "html" and "HTML" in doc.error


def test_broken_xml_is_error():
    doc = parse_sitemap("<urlset><url><loc>x</loc></urlset>")
    assert doc.kind == "error" and "XML" in doc.error


def test_unknown_root():
    doc = parse_sitemap("<rss><channel/></rss>")
    assert doc.kind == "root" and "루트" in doc.error


def test_empty_content():
    assert parse_sitemap("   ").kind == "empty"


def test_bom_before_xml():
    doc = parse_sitemap("\ufeff" + URLSET)
    assert doc.kind == "urlset"


def test_whitespace_before_xml_declaration_is_invalid():
    # XML 선언 앞의 공백·개행은 규격 위반이다 — 실제로 사이트맵이 통째로 버려지는 흔한 이유.
    doc = parse_sitemap("\n" + URLSET)
    assert doc.kind == "error"


def test_url_without_loc_is_skipped():
    doc = parse_sitemap("<urlset><url><lastmod>2026-12-09</lastmod></url></urlset>")
    assert doc.entries == []


def test_alternates_parsed():
    text = """<urlset xmlns:xhtml="http://www.w3.org/1999/xhtml">
      <url><loc>https://e.com/a</loc>
        <xhtml:link rel="alternate" hreflang="en" href="https://e.com/en/a"/></url></urlset>"""
    entry = parse_sitemap(text).entries[0]
    assert entry.alternates == [("en", "https://e.com/en/a")]


def test_bad_lastmod_flagged():
    text = "<urlset><url><loc>https://e.com/a</loc><lastmod>2026.12.09</lastmod></url></urlset>"
    entry = parse_sitemap(text).entries[0]
    assert entry.lastmod is None and entry.lastmod_issue == "bad-format"


def test_load_sitemaps_reads_every_file(tmp_path):
    (tmp_path / "sitemap.xml").write_text(URLSET, encoding="utf-8")
    docs = load_sitemaps(tmp_path)
    assert len(docs) == 1 and docs[0].rel == "sitemap.xml"


def test_child_is_not_counted_as_root(tmp_path):
    (tmp_path / "sitemap.xml").write_text(INDEX, encoding="utf-8")
    (tmp_path / "sitemap-posts.xml").write_text(URLSET, encoding="utf-8")
    docs = {doc.rel: doc for doc in load_sitemaps(tmp_path)}
    assert set(docs) == {"sitemap.xml", "sitemap-posts.xml"}
    index = docs["sitemap.xml"]
    assert index.children[0].loaded is True
    assert index.children[1].loaded is False
    assert docs["sitemap-posts.xml"].depth == 1


def test_child_loaded_by_filename_not_path(tmp_path):
    (tmp_path / "sitemap.xml").write_text(
        "<sitemapindex><sitemap><loc>https://e.com/x/sitemap-posts.xml</loc></sitemap></sitemapindex>",
        encoding="utf-8")
    (tmp_path / "sitemap-posts.xml").write_text(URLSET, encoding="utf-8")
    docs = {doc.rel: doc for doc in load_sitemaps(tmp_path)}
    assert len(docs) == 2
    assert "sitemap-posts.xml" in docs


def test_gzip_sitemap(tmp_path):
    path = tmp_path / "sitemap.xml.gz"
    path.write_bytes(gzip.compress(URLSET.encode("utf-8")))
    doc = load_sitemaps(tmp_path)[0]
    assert doc.gzip is True and len(doc.entries) == 2


def test_gzip_without_suffix_is_detected(tmp_path):
    (tmp_path / "sitemap.xml").write_bytes(gzip.compress(URLSET.encode("utf-8")))
    doc = load_sitemaps(tmp_path)[0]
    assert doc.gzip is True and doc.kind == "urlset"


def test_broken_gzip_falls_back_to_bytes(tmp_path):
    (tmp_path / "sitemap.xml.gz").write_bytes(b"\x1f\x8bnot-really")
    doc = load_sitemaps(tmp_path)[0]
    assert doc.kind in ("error", "html", "empty", "root")


def test_index_of_index_has_depth_two(tmp_path):
    root_index = ("<sitemapindex><sitemap><loc>https://e.com/s2.xml</loc>"
                  "</sitemap></sitemapindex>")
    second = ("<sitemapindex><sitemap><loc>https://e.com/s3.xml</loc>"
              "</sitemap></sitemapindex>")
    (tmp_path / "sitemap.xml").write_text(root_index, encoding="utf-8")
    (tmp_path / "s2.xml").write_text(second, encoding="utf-8")
    (tmp_path / "s3.xml").write_text(URLSET, encoding="utf-8")
    docs = {doc.rel: doc for doc in load_sitemaps(tmp_path)}
    assert docs["s2.xml"].depth == 1
    # 인덱스의 인덱스 — 깊이 2 는 한도(1)를 넘는다
    assert docs["s3.xml"].depth == 2


def test_size_recorded(tmp_path):
    (tmp_path / "sitemap.xml").write_text(URLSET, encoding="utf-8")
    doc = load_sitemaps(tmp_path)[0]
    assert doc.size == len(URLSET.encode("utf-8"))
    assert doc.size < MAX_BYTES


def test_non_xml_files_ignored(tmp_path):
    (tmp_path / "readme.txt").write_text("hi", encoding="utf-8")
    (tmp_path / "sitemap.xml").write_text(URLSET, encoding="utf-8")
    assert len(load_sitemaps(tmp_path)) == 1


def test_nested_folder_sitemap(tmp_path):
    (tmp_path / "public").mkdir()
    (tmp_path / "public" / "sitemap.xml").write_text(URLSET, encoding="utf-8")
    docs = load_sitemaps(tmp_path)
    assert docs[0].rel == "public/sitemap.xml"


@pytest.mark.parametrize("root_tag", ["urlset", "sitemapindex"])
def test_namespaced_and_plain_roots(root_tag):
    text = f"<{root_tag}><{'url' if root_tag == 'urlset' else 'sitemap'}>" \
           f"<loc>https://e.com/a</loc></{'url' if root_tag == 'urlset' else 'sitemap'}></{root_tag}>"
    doc = parse_sitemap(text)
    assert doc.kind == root_tag


def test_utf8_loc_preserved():
    text = "<urlset><url><loc>https://e.com/공백</loc></url></urlset>"
    assert parse_sitemap(text).entries[0].loc == "https://e.com/공백"
