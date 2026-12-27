"""Go 템플릿 정적 검사."""

from __future__ import annotations

from alert_guard import promql as P
from alert_guard import templates as T


def _ids(text, **kw):
    report = T.analyze_template(text, **kw)
    return [issue.rule_id for issue in report.issues]


def test_plain_text_has_no_issues():
    assert _ids("just text, no template", is_label=False) == []


def test_stray_close_braces_are_text():
    assert _ids('patch -p \'{"spec":{"x":1}}\'', is_label=False) == []


def test_balanced_if_end_ok():
    assert _ids("{{ if eq $value 0 }}down{{ else }}up{{ end }} {{ $value | humanize }}", is_label=False) == []


def test_balanced_range_end_ok():
    assert _ids("{{ range $k, $v := $labels }}{{ $k }}={{ $v }} {{ end }}", is_label=False) == []


def test_range_declared_vars_known():
    assert _ids("{{ range $k, $v := $labels }}{{ $v }}{{ end }}", is_label=False) == []


def test_unclosed_action():
    assert "template-unclosed" in _ids("oops {{ $labels.job ", is_label=False)


def test_empty_action():
    assert "template-empty" in _ids("{{ }}", is_label=False)


def test_unbalanced_control():
    assert "template-unbalanced-control" in _ids("{{ if eq $value 0 }}down", is_label=False)


def test_extra_end():
    assert "template-unbalanced-control" in _ids("x{{ end }}", is_label=False)


def test_value_in_label():
    assert "template-value-in-label" in _ids("{{ $value }}", is_label=True)


def test_control_in_label():
    assert "template-control-in-label" in _ids("{{ if eq $value 0 }}x{{ end }}", is_label=True)


def test_label_absent_with_closed_set():
    info = P.label_info(P.parse("sum by (job) (up)"))
    assert "template-label-absent" in _ids("{{ $labels.instance }}", is_label=False, label_info=info)


def test_label_present_with_closed_set():
    info = P.label_info(P.parse("sum by (job) (up)"))
    assert "template-label-absent" not in _ids("{{ $labels.job }}", is_label=False, label_info=info)


def test_label_allowed_by_rule_labels():
    info = P.label_info(P.parse("sum by (job) (up)"))
    assert "template-label-absent" not in _ids("{{ $labels.team }}", is_label=False, label_info=info,
                                               rule_labels={"team"})


def test_excluded_label_reported():
    info = P.label_info(P.parse("sum without (instance) (up)"))
    assert "template-label-absent" in _ids("{{ $labels.instance }}", is_label=False, label_info=info)


def test_open_set_does_not_guess():
    info = P.label_info(P.parse("up"))
    assert "template-label-absent" not in _ids("{{ $labels.instance }}", is_label=False, label_info=info)


def test_bad_labels_ref():
    assert "template-bad-labels-ref" in _ids("{{ $label.job }}", is_label=False)
    assert "template-bad-labels-ref" in _ids('{{ $labels.foo-bar }}', is_label=False)


def test_unknown_variable():
    assert "template-unknown-variable" in _ids("{{ $extra }}", is_label=False)


def test_known_globals_ok():
    assert _ids("{{ $value | humanize }} {{ $labels }} {{ $externalLabels }} {{ $externalURL }}", is_label=False) == []


def test_unknown_function():
    assert "template-unknown-function" in _ids("{{ humanizeSeconds $value }}", is_label=False)


def test_known_functions_ok():
    assert _ids("{{ $value | humanizePercentage }} {{ humanizeDuration $value }} {{ printf \"%.2f\" $value }}",
                is_label=False) == []


def test_query_function():
    assert "template-query-function" in _ids('{{ query "up" | first | value }}', is_label=False)


def test_humanize_missing_and_present():
    assert "template-humanize-missing" in _ids("{{ $value }}", is_label=False)
    assert "template-humanize-missing" not in _ids("{{ $value | humanize }}", is_label=False)


def test_annotation_too_long_even_without_template():
    assert "template-annotation-too-long" in _ids("x" * 501, is_label=False)
    assert "template-annotation-too-long" not in _ids("x" * 500, is_label=False)


def test_label_chunks_counted():
    report = T.analyze_template("{{ $labels.job }} / {{ $value | humanize }}", is_label=False)
    assert report.chunks == 2 and report.issues == []
