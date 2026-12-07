"""compose · k8s · Dockerfile · 워크플로 · gitignore 읽기."""

from __future__ import annotations

from env_guard import settings
from env_guard.model import COMPOSE, CONFIGMAP, DOCKERFILE, SECRET, WORKLOAD


def test_compose_dict_environment():
    layer, usages = settings.parse_compose(
        "services:\n  api:\n    environment:\n      A: one\n      B: 2\n", "docker-compose.yml")
    assert layer.kind == COMPOSE
    assert layer.keys() == {"A", "B"}
    assert layer.get("A").value == "one"


def test_compose_list_environment():
    layer, _ = settings.parse_compose(
        "services:\n  api:\n    environment:\n      - A=one\n      - B\n", "c.yml")
    assert layer.get("A").value == "one"
    assert layer.get("B").value is None
    assert layer.get("B").has("no-value")


def test_compose_secret_value_flagged():
    layer, _ = settings.parse_compose(
        "services:\n  api:\n    environment:\n      API_KEY: sk_live_abcdef123456\n", "c.yml")
    assert layer.get("API_KEY").has("secret-value")


def test_compose_interpolation_not_a_value():
    layer, _ = settings.parse_compose(
        "services:\n  api:\n    environment:\n      API_KEY: ${API_KEY}\n", "c.yml")
    assert "API_KEY" not in layer.keys()  # 순수 보간은 선언이 아니다


def test_compose_env_files():
    layer, _ = settings.parse_compose("services:\n  api:\n    env_file: .env.prod\n", "c.yml")
    assert layer.meta["env_files"] == [{"service": "api", "file": ".env.prod"}]


def test_compose_env_files_list():
    layer, _ = settings.parse_compose(
        "services:\n  api:\n    env_file:\n      - .env\n      - .env.local\n", "c.yml")
    assert len(layer.meta["env_files"]) == 2


def test_compose_build_args():
    layer, _ = settings.parse_compose(
        "services:\n  api:\n    build:\n      args:\n        NPM_TOKEN: npm_abcdef123456\n", "c.yml")
    assert layer.get("NPM_TOKEN").has("build-arg")
    assert layer.get("NPM_TOKEN").has("secret-value")


def test_compose_interpolation_usage():
    _, usages = settings.parse_compose(
        "services:\n  api:\n    environment:\n      A: ${A}\n      B: ${B:?need B}\n      C: ${C:-x}\n", "c.yml")
    by_key = {u.key: u for u in usages}
    assert by_key["A"].access == "default"
    assert by_key["B"].access == "hard"
    assert by_key["C"].default == "x"


def test_compose_multiple_services():
    layer, _ = settings.parse_compose(
        "services:\n  a:\n    environment:\n      X: 1\n  b:\n    environment:\n      Y: 2\n", "c.yml")
    assert {e.service for e in layer.entries} == {"a", "b"}


def test_compose_broken_yaml():
    layer, usages = settings.parse_compose("services: [\n", "c.yml")
    assert layer.meta["parse_error"] is True
    assert usages == []


def test_k8s_configmap():
    layers, refs, usages = settings.parse_k8s(
        "kind: ConfigMap\nmetadata:\n  name: app\n"
        "data:\n  DB_HOST: db\n  API_KEY: sk_live_abcdef123456\n", "cm.yaml")
    assert layers[0].kind == CONFIGMAP
    assert layers[0].keys() == {"DB_HOST", "API_KEY"}
    assert layers[0].get("API_KEY").has("secret-value")


def test_k8s_secret_stringdata_flag():
    layers, _, _ = settings.parse_k8s(
        "kind: Secret\nmetadata:\n  name: s\nstringData:\n  pw: hunter2\n", "s.yaml")
    assert layers[0].kind == SECRET
    assert layers[0].get("pw").has("stringdata")


def test_k8s_secret_data_no_stringdata_flag():
    layers, _, _ = settings.parse_k8s(
        "kind: Secret\nmetadata:\n  name: s\ndata:\n  pw: aHVudGVyMg==\n", "s.yaml")
    assert not layers[0].get("pw").has("stringdata")


def test_k8s_deployment_env_and_refs():
    doc = """kind: Deployment
metadata:
  name: api
spec:
  template:
    spec:
      containers:
        - name: api
          env:
            - name: DATABASE_URL
              valueFrom:
                secretKeyRef:
                  name: app-secret
                  key: url
            - name: SMTP_PASSWORD
              value: hunter2
          envFrom:
            - configMapRef:
                name: app-config
"""
    layers, refs, _ = settings.parse_k8s(doc, "d.yaml")
    assert layers[0].kind == WORKLOAD
    assert layers[0].get("SMTP_PASSWORD").has("secret-value")
    pairs = [(r.kind, r.name, r.key, r.env) for r in refs]
    assert ("secret", "app-secret", "url", "DATABASE_URL") in pairs
    assert ("configmap", "app-config", "", "") in pairs


def test_k8s_multiple_docs():
    doc = "kind: ConfigMap\nmetadata:\n  name: a\ndata:\n  X: 1\n---\nkind: Secret\nmetadata:\n  name: b\ndata:\n  Y: 2\n"
    layers, _, _ = settings.parse_k8s(doc, "all.yaml")
    assert [l.kind for l in layers] == [CONFIGMAP, SECRET]


def test_k8s_unknown_kind_ignored():
    layers, refs, _ = settings.parse_k8s("kind: Service\nmetadata:\n  name: x\n", "svc.yaml")
    assert layers == [] and refs == []


def test_dockerfile_env_and_arg():
    layer = settings.parse_dockerfile(
        "FROM python:3.12\nENV PORT=8000\nENV A=1 B=2\nARG NPM_TOKEN=npm_abcdef\n", "Dockerfile")
    assert layer.kind == DOCKERFILE
    assert layer.get("PORT").value == "8000"
    assert layer.get("A").value == "1"
    assert layer.get("B").value == "2"
    assert layer.get("NPM_TOKEN").has("build-arg")
    assert layer.get("NPM_TOKEN").has("secret-value")


def test_dockerfile_legacy_env_form():
    layer = settings.parse_dockerfile("FROM x\nENV MODE production\n", "Dockerfile")
    assert layer.get("MODE").value == "production"


def test_workflow_env_and_echo():
    layer, notes = settings.parse_workflow(
        "name: x\non: push\njobs:\n  a:\n    env:\n      DEPLOY_TOKEN: ${{ secrets.DEPLOY_TOKEN }}\n"
        "    steps:\n      - run: echo $DEPLOY_TOKEN\n", ".github/workflows/x.yml")
    assert layer.keys() == {"DEPLOY_TOKEN"}
    assert layer.meta["secret_expressions"] == {"DEPLOY_TOKEN"}
    assert any(n.kind == "echo" for n in notes)


def test_workflow_without_echo_has_no_note():
    _, notes = settings.parse_workflow("name: x\non: push\njobs: {}\n", "w.yml")
    assert notes == []


def test_gitignore_parse():
    assert settings.parse_gitignore("# x\n\n.env\nnode_modules/\n") == [".env", "node_modules/"]


def test_gitignore_covers_env():
    assert settings.gitignore_covers([".env"], ".env")
    assert settings.gitignore_covers([".env*"], ".env.production")
    assert settings.gitignore_covers(["*.env"], "prod.env")
    assert settings.gitignore_covers(["*"], ".env")


def test_gitignore_negative_rule_keeps_example():
    patterns = [".env", ".env.*", "!.env.example"]
    assert settings.gitignore_covers(patterns, ".env")
    assert not settings.gitignore_covers(patterns, ".env.example")


def test_gitignore_unrelated_patterns():
    assert not settings.gitignore_covers(["node_modules/", "__pycache__/"], ".env")


def test_gitignore_directory_rule_ignored():
    assert not settings.gitignore_covers(["node_modules/"], ".env")
