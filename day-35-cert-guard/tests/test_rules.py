"""규칙 카탈로그 불변 조건."""

from __future__ import annotations

from collections import Counter

from cert_guard import rules as R


def test_catalog_shape():
    assert len(R.RULES) == 120
    ids = [r.id for r in R.RULES]
    assert len(ids) == len(set(ids))
    assert set(r.group for r in R.RULES) == set(R.GROUPS)
    assert set(R.GROUP_KO) == set(R.GROUPS)
    for r in R.RULES:
        assert r.severity in (R.BLOCK, R.WARN, R.INFO)
        assert r.title and r.fine_when and r.advice
        assert r.id == r.id.lower() and " " not in r.id
    assert R.BY_ID["pem-empty"] is R.RULES[0]


def test_group_counts_and_summary():
    counts = Counter(r.group for r in R.RULES)
    assert counts == {"pem": 18, "parse": 11, "time": 11, "chain": 17, "trust": 8, "host": 14,
                      "key": 15, "ext": 20, "policy": 6}
    sev = Counter(r.severity for r in R.RULES)
    assert sev[R.BLOCK] + sev[R.WARN] + sev[R.INFO] == 120
    assert sev[R.BLOCK] > 20 and sev[R.WARN] > 35 and sev[R.INFO] > 15
    assert R.summary_counts() == {R.BLOCK: sev[R.BLOCK], R.WARN: sev[R.WARN], R.INFO: sev[R.INFO]}
    assert R.WEIGHTS == {R.BLOCK: -25, R.WARN: -8, R.INFO: 0}


def test_by_group():
    assert len(R.by_group()) == 120
    assert len(R.by_group("pem")) == 18
    assert all(r.group == "trust" for r in R.by_group("trust"))
    assert R.by_group("nope") == []


def test_rule_ids_use_expected_prefixes():
    prefix = {"pem": ("pem-", "private-key-"), "parse": ("cert-",), "time": ("time-",),
              "chain": ("chain-",), "trust": ("trust-",), "host": ("host-",), "key": ("key-",),
              "ext": ("ext-",), "policy": ("policy-",)}
    for r in R.RULES:
        assert r.id.startswith(prefix[r.group]), r.id
