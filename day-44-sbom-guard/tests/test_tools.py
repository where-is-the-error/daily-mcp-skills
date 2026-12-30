"""실측·대조 도구의 순수 부분과 규칙 카탈로그 수치."""

from __future__ import annotations

import json
from pathlib import Path

from sbom_guard.rule_defs import (AREA_ORDER, BLOCK, HOLD, NOTE, RULE_COUNT, RULES, WARN,
                                  count_by_area, count_by_severity, fixable_rules)


def test_rule_counts_pinned():
    assert RULE_COUNT == 146
    assert count_by_severity() == {BLOCK: 55, WARN: 61, NOTE: 28, HOLD: 2}
    assert count_by_area() == {"doc": 17, "meta": 12, "comp": 27, "dep": 14, "lic": 22,
                               "hash": 10, "vex": 11, "complete": 8, "spdx": 25}
    assert len(RULES) == 146
    assert len(fixable_rules()) == 18


def test_all_rules_have_labels_and_areas():
    from sbom_guard.rule_defs import AREA_LABEL
    for r in RULES.values():
        assert r.area in AREA_ORDER and r.summary
        assert r.severity in (BLOCK, WARN, NOTE, HOLD)
        assert AREA_LABEL[r.area]


def test_corpus_probe_collect_groups(tmp_path):
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import corpus_probe
    corpus = tmp_path / "corpus"
    (corpus / "bom-examples" / "a").mkdir(parents=True)
    (corpus / "bom-examples" / "a" / "bom.json").write_text("{}", encoding="utf-8")
    core = corpus / "snaps" / "core-java" / "src" / "test" / "resources" / "1.6"
    core.mkdir(parents=True)
    (core / "valid-bom-1.6.json").write_text("{}", encoding="utf-8")
    spdx = corpus / "snaps" / "spdx-examples" / "x"
    spdx.mkdir(parents=True)
    (spdx / "a.spdx.json").write_text("{}", encoding="utf-8")
    groups = corpus_probe.collect_groups(corpus)
    assert len(groups["bom-examples"]) == 1
    assert len(groups["core-java"]) == 1
    assert len(groups["spdx-examples"]) == 1


def test_crosscheck_all_json(tmp_path):
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import crosscheck
    corpus = tmp_path / "corpus"
    (corpus / "bom-examples").mkdir(parents=True)
    (corpus / "bom-examples" / "bom.json").write_text("{}", encoding="utf-8")
    assert len(crosscheck._all_json(corpus)) == 1


def test_report_header_and_overview():
    from sbom_guard.report import overview_lines
    text = "\n".join(overview_lines())
    assert "sbom-guard" in text and "146" in text
    assert "XML·tag-value·SPDX 3.x" in text


def test_missing_examples_files_exist():
    from helpers import EXAMPLES
    for rel in ("before/cyclonedx/bom.json", "before/spdx/sbom.spdx.json",
                "after/cyclonedx/bom.json", "after/spdx/sbom.spdx.json"):
        p = EXAMPLES / rel
        assert p.is_file(), rel
        json.loads(p.read_text(encoding="utf-8"))
