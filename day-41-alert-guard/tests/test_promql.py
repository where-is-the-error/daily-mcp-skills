"""PromQL 파서 — 읽히는 식, 거부하는 식, 출력 라벨 추정."""

from __future__ import annotations

import pytest

from alert_guard import promql as P


@pytest.mark.parametrize("text", [
    'up == 0',
    'up{job="api"} == 0',
    'sum by (job) (rate(http_requests_total{code=~"5.."}[5m])) > 0.05',
    'sum(rate(http_requests_total[5m])) BY (job) > 0',          # 키워드 대소문자 무시
    'up{job="api"} == 0 and ON (instance) up{job="api"} == 0',
    'a / b > 0 unless on(job) c',
    'histogram_quantile(0.95, sum by (le, job) (rate(x_bucket[5m])))',
    'label_replace(up == 0, "svc", "$1", "job", "(.*)")',
    'rate(x_total[5m] offset 1h) > 0',
    'max(x_total offset 72h) > 0',
    'present_over_time(x_total[5m] offset 2h) > 0',
    'max_over_time(rate(x_total[5m])[1h:5m]) > 0',
    'max_over_time(rate(x_total[5m])[1h:]) > 0',
    'up @ 1700000000 == 0',
    'up @ start() == 0',
    '-2 ^ 2 + 1',
    'topk(3, up) > 0',
    'count_values("version", build_info) > 0',
    '{"metric.🔥", "label^💩"="baz 🤌"} > 0',
    'up{job=~"(?i)API|web"} == 0',
    'rate(x_total[10m]) * on(job) group_left(cluster) kube_pod_info > 0',
    'x{a="1"} or on() vector(0)',
    'time() - process_start_time_seconds > 3600',
    'avg without (instance) (node_load1) > 5',
    '# comment only before\nup == 0',
    '1.5e3 * up > 0',
    '0x10 + up > 0',
])
def test_valid_exprs_parse(text):
    node = P.parse(text)
    assert node is not None


@pytest.mark.parametrize("text, kind", [
    ("", "empty_expr"),
    ("up{job=\"api\"", "unclosed_brace"),
    ("sum(up == 0", "unclosed_paren"),
    ("rate(up[5m", "unclosed_bracket"),
    ("up{job=\"api} == 0", "unclosed_string"),
    ("up == 0 ~ 1", "unexpected_char"),
    ("up == 0 0", "unexpected_token"),
    ("up ==", "unexpected_eof"),
    ("humanize_rate(up[5m]) > 0", "unknown_function"),
    ("rate(up[5m], 1) > 0", "arity"),
    ("rate(up) > 0", "arg_type"),
    ("sum(x_total[5m]) > 0", "arg_type"),          # sum 은 벡터를 받아야
    ("rate(x_total[0m]) > 0", "invalid_duration"),
    ("rate(x_total[5q]) > 0", "invalid_duration"),
    ('{job=~".*"} == 0', "empty_selector"),
    ("{}", "empty_selector"),
    ("sum by (1bad) (up)", "bad_label"),
    ("up{job=api} == 0", "bad_matcher"),
    ("up{job=\"api\" == 0", "bad_matcher"),
    ("up == 0 offset", "invalid_duration"),
    ("up offset 1h offset 2h == 0", "unexpected_token"),
    ('up{job=~"["} == 0', "invalid_regex"),
    ("1 > 0", "scalar_comparison_no_bool"),
    ("vector(1) and 1", "set_op_scalar"),
    ("5m", "unexpected_token"),
    ("1 > bool 0", None),                            # bool 이 있으면 유효
    ("sum by (job,) (up)", "unexpected_token"),
])
def test_error_kinds(text, kind):
    if kind is None:
        assert P.parse(text) is not None
        return
    with pytest.raises(P.ParseError) as info:
        P.parse(text)
    assert info.value.kind == kind, f"{text!r} → {info.value.kind} ({info.value.message})"


def test_unary_minus_power_precedence():
    node = P.parse("-2^2")
    assert isinstance(node, P.Unary) and isinstance(node.expr, P.Binary) and node.expr.op == "^"


def test_power_right_associative():
    node = P.parse("2^3^2")
    assert isinstance(node, P.Binary) and isinstance(node.right, P.Binary)


def test_binary_modifiers():
    node = P.parse('rate(x_total[5m]) * on(job) group_left(cluster) kube_pod_info')
    assert isinstance(node, P.Binary)
    assert node.matching == "on" and node.match_labels == ["job"]
    assert node.group == "group_left" and node.include_labels == ["cluster"]


def test_comparison_bool_modifier():
    node = P.parse("up > bool 0")
    assert isinstance(node, P.Binary) and node.bool_mod is True


def test_types():
    assert P.expr_type(P.parse("1")) == "scalar"
    assert P.expr_type(P.parse("up")) == "vector"
    assert P.expr_type(P.parse("up[5m]")) == "matrix"
    assert P.expr_type(P.parse("rate(x_total[5m])[1h:5m]")) == "matrix"
    assert P.expr_type(P.parse("time()")) == "scalar"
    assert P.expr_type(P.parse('"s"')) == "string"
    assert P.expr_type(P.parse("up * 2")) == "vector"


def test_metrics_and_functions():
    node = P.parse('sum by (job) (rate(http_requests_total{code=~"5.."}[5m])) / sum by (job) (rate(http_requests_total[1m]))')
    assert P.metrics(node) == {"http_requests_total"}
    assert [c.func for c in P.calls(node)] == ["rate", "rate"]
    assert [a.op for a in P.aggregates(node)] == ["sum", "sum"]


def test_range_windows():
    node = P.parse("max_over_time(rate(x_total[5m])[1h:5m]) > 0")
    windows = P.range_windows(node)
    assert [fn for fn, _, _ in windows] == ["max_over_time", "rate", "subquery"]
    assert [(sec) for _, sec, _ in windows] == [3600.0, 300.0, 3600.0]


def test_has_top_level_comparison():
    assert P.has_top_level_comparison(P.parse("up == 0"))
    assert P.has_top_level_comparison(P.parse("up == 0 and on() up == 0"))
    assert P.has_top_level_comparison(P.parse("(a / b) > 0.05"))
    assert not P.has_top_level_comparison(P.parse("sum(a > 0)"))
    assert not P.has_top_level_comparison(P.parse("(a > 0) * 2"))


def test_top_level_aggregate():
    agg = P.top_level_aggregate(P.parse("sum(rate(x_total[5m])) > 0"))
    assert agg is not None and agg.op == "sum" and agg.grouping is None
    agg2 = P.top_level_aggregate(P.parse("sum by (job) (up)"))
    assert agg2 is not None and agg2.grouping == ["job"]


def test_label_info_aggregation_by():
    info = P.label_info(P.parse('sum by (job) (rate(http_requests_total{code=~"5.."}[5m]))'))
    assert info.closed == {"job"}


def test_label_info_aggregation_without():
    info = P.label_info(P.parse("sum without (instance) (up)"))
    assert info.closed is None and "instance" in info.excluded


def test_label_info_plain_aggregation_is_empty():
    info = P.label_info(P.parse("sum(up)"))
    assert info.closed == set()


def test_label_info_absent_keeps_equality_labels():
    info = P.label_info(P.parse('absent(up{job="api", instance=~"a.*"})'))
    assert info.closed == {"job"}


def test_label_info_histogram_quantile_drops_le():
    info = P.label_info(P.parse("histogram_quantile(0.9, sum by (le, job) (rate(x_bucket[5m])))"))
    assert info.closed == {"job"} and "le" in info.excluded


def test_label_info_binary_on():
    info = P.label_info(P.parse("a * on(job) b"))
    assert info.closed == {"job"}


def test_label_info_binary_default_keeps_left_closed():
    info = P.label_info(P.parse("sum by (job) (a) / sum by (job) (b)"))
    assert info.closed == {"job"}


def test_label_info_vector_scalar():
    assert P.label_info(P.parse("vector(1)")).closed == set()


def test_label_info_extra_labels():
    info = P.label_info(P.parse("sum by (job) (up)"), extra={"team", "alertname"})
    assert {"job", "team", "alertname"} <= info.closed


@pytest.mark.parametrize("pattern, ok", [
    ("api|web", True), ("(?i)api", True), ("[a-z]+", True),
    ("(?=api).*", False), ("(?!api).*", False), ("(a)\\1", False), ("[", False),
])
def test_regex_ok(pattern, ok):
    assert P.regex_ok(pattern)[0] is ok


def test_regex_matches_is_anchored():
    assert P.regex_matches("api", "api")
    assert not P.regex_matches("api", "api-1")
    assert P.regex_matches("api|web", "web")
    assert not P.regex_matches("api|web", "web2")


def test_selector_matches_empty():
    sel = P.parse('{job=~".*"}') if False else None
    assert sel is None
    m = P.Matcher("job", "=~", ".*")
    assert m.matches_empty()
    assert not P.Matcher("job", "=~", ".+").matches_empty()
    assert P.Matcher("job", "=", "").matches_empty()
    assert not P.Matcher("job", "=", "api").matches_empty()
    assert not P.Matcher("job", "!=", "").matches_empty()
    assert P.Matcher("job", "!~", ".*").matches_empty() is False


def test_valid_label_name():
    assert P.valid_label_name("job")
    assert not P.valid_label_name("__name__")
    assert not P.valid_label_name("bad-name")
    assert not P.valid_label_name("1abc")


def test_quoted_metric_name_selector():
    node = P.parse('{"http.requests.total", job="api"} == 0')
    sels = P.vector_selectors(node)
    assert sels[0].metric == "http.requests.total"


def test_matcher_position_for_errors():
    with pytest.raises(P.ParseError) as info:
        P.parse("sum by (job) (\n  rate(x_total[5m])\n")
    assert info.value.pos is not None and info.value.pos >= 0
