"""읽기 — 여러 문서·List·JSON·템플릿·깨진 YAML·중복 키."""

from __future__ import annotations

import pytest

from k8s_guard.loader import load_bundle, looks_templated


def test_multi_document_counts(make_bundle):
    bundle = make_bundle({"a.yaml": """apiVersion: v1
kind: ConfigMap
metadata: {name: one}
---
apiVersion: v1
kind: ConfigMap
metadata: {name: two}
""", "b.yaml": """apiVersion: v1
kind: Namespace
metadata: {name: app}
"""})
    assert [doc.name for doc in bundle.docs] == ["one", "two", "app"]
    assert [doc.order for doc in bundle.docs] == [0, 1, 2]
    assert bundle.files[0].documents == 2


def test_list_kind_is_flattened(make_bundle):
    bundle = make_bundle({"list.yaml": """apiVersion: v1
kind: List
items:
  - apiVersion: v1
    kind: ConfigMap
    metadata: {name: a, namespace: app}
  - apiVersion: v1
    kind: Secret
    metadata: {name: b, namespace: app}
"""})
    assert [doc.kind for doc in bundle.docs] == ["ConfigMap", "Secret"]
    assert bundle.docs[1].namespace == "app"


def test_json_manifest(make_bundle):
    bundle = make_bundle({"app.json": '{"apiVersion": "v1", "kind": "ConfigMap", '
                                       '"metadata": {"name": "j"}}'})
    assert bundle.docs[0].name == "j"


def test_templated_file_is_skipped_with_note(make_bundle):
    bundle = make_bundle({
        "chart/templates/app.yaml": "{{- if .Values.on }}\nkind: ConfigMap\n{{- end }}\n",
        "plain.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata: {name: ok}\n"})
    assert [doc.name for doc in bundle.docs] == ["ok"]
    assert any(flag.templated for flag in bundle.files)
    assert any("템플릿" in note for note in bundle.notes)


def test_looks_templated():
    assert looks_templated("{{ .Values.x }}")
    assert looks_templated("{% if x %}")
    assert not looks_templated("apiVersion: v1\n")


def test_broken_yaml_is_recorded_and_others_survive(make_bundle):
    bundle = make_bundle({
        "bad.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: x\n data:\n  a: b\n",
        "good.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata: {name: good}\n"})
    assert [doc.name for doc in bundle.docs] == ["good"]
    bad = [info for info in bundle.files if info.rel == "bad.yaml"][0]
    assert "줄" in bad.error


def test_duplicate_yaml_key_is_recorded(make_bundle):
    bundle = make_bundle({"dup.yaml": """apiVersion: apps/v1
kind: Deployment
metadata: {name: web}
spec:
  replicas: 1
  replicas: 2
  selector: {matchLabels: {app: web}}
  template:
    metadata: {labels: {app: web}}
    spec:
      containers: [{name: web, image: nginx:1.25}]
"""})
    assert bundle.files[0].duplicate_keys == ["replicas"]
    assert bundle.docs[0].spec()["replicas"] == 2  # 마지막 값이 이긴다


def test_non_ascii_file_is_recorded(make_bundle):
    bundle = make_bundle({
        "cp949.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata: {name: 한글}\n".encode("cp949"),
        "good.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata: {name: good}\n"})
    assert [doc.name for doc in bundle.docs] == ["good"]
    assert any("UTF-8" in info.error for info in bundle.files)


def test_skip_library_folders(make_bundle):
    bundle = make_bundle({
        "node_modules/pkg/x.yaml": "kind: ConfigMap\n",
        "app.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata: {name: app}\n"})
    assert [doc.name for doc in bundle.docs] == ["app"]
    assert any("node_modules" in note for note in bundle.notes)


def test_non_mapping_document_is_flagged(make_bundle):
    bundle = make_bundle({"x.yaml": "- just\n- a\n- list\n"})
    assert bundle.docs[0].error
    assert bundle.files[0].documents == 1


def test_missing_path_raises():
    with pytest.raises(FileNotFoundError):
        load_bundle("/nonexistent/manifests")


def test_empty_folder_raises(tmp_path):
    (tmp_path / "empty").mkdir()
    with pytest.raises(ValueError):
        load_bundle(tmp_path / "empty")


def test_only_broken_files_still_returns_bundle(make_bundle):
    bundle = make_bundle({"bad.yaml": "kind: ConfigMap\n  bad: [\n"})
    assert bundle.docs == []
    assert bundle.files[0].error
    assert any("파싱" in note for note in bundle.notes)


def test_single_file_path(make_bundle):
    bundle = make_bundle({"one.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata: {name: solo}\n"})
    again = load_bundle(bundle.root / "one.yaml")
    assert again.docs[0].name == "solo"
    assert again.files[0].rel == "one.yaml"
