"""설정·비밀 — 참조·키·env·볼륨."""

from __future__ import annotations

from conftest import deployment

CONFIGMAP = """apiVersion: v1
kind: ConfigMap
metadata: {name: cfg, namespace: app}
data:
  LOG_LEVEL: info
  app.conf: "x=1"
"""


def _pod(env: str = "", volumes: str = "", mounts: str = "", name: str = "web") -> str:
    extra = ""
    if volumes:
        extra = "      volumes:\n" + volumes
    text = f"""        - name: {name}
          image: "nginx:1.25.3@sha256:4444444444444444444444444444444444444444444444444444444444444444"
          resources:
            requests: {{cpu: 100m, memory: 128Mi}}
            limits: {{cpu: 100m, memory: 128Mi}}
          readinessProbe: {{httpGet: {{path: /ready, port: 8080}}}}
          livenessProbe: {{httpGet: {{path: /live, port: 8080}}}}
"""
    if env:
        text += env
    if mounts:
        text += mounts
    return deployment(text, extra=extra)


def test_configmap_key_found_in_own_namespace(rules_of):
    env = """          env:
            - name: LOG_LEVEL
              valueFrom: {configMapKeyRef: {name: cfg, key: LOG_LEVEL}}
"""
    assert "configmap-key-missing" not in rules_of({"c.yaml": CONFIGMAP, "x.yaml": _pod(env)})


def test_configmap_in_other_namespace_is_missing(rules_of):
    env = """          env:
            - name: LOG_LEVEL
              valueFrom: {configMapKeyRef: {name: cfg, key: LOG_LEVEL}}
"""
    other = CONFIGMAP.replace("namespace: app", "namespace: other")
    assert "configmap-ref-missing" in rules_of({"c.yaml": other, "x.yaml": _pod(env)})


def test_secret_stringdata_key_counts(rules_of):
    secret = """apiVersion: v1
kind: Secret
metadata: {name: db, namespace: app}
stringData:
  password: hunter2
"""
    env = """          env:
            - name: DB_PASSWORD
              valueFrom: {secretKeyRef: {name: db, key: password}}
"""
    rules = rules_of({"s.yaml": secret, "x.yaml": _pod(env)})
    assert "secret-key-missing" not in rules and "literal-secret" not in rules


def test_optional_envfrom_is_info_only(rules_of):
    env = """          envFrom:
            - configMapRef: {name: absent, optional: true}
"""
    rules = rules_of({"x.yaml": _pod(env)})
    assert "envfrom-configmap-missing" not in rules and "optional-ref-missing" in rules


def test_optional_volume_is_not_a_block(rules_of):
    volumes = "        - name: cfg\n          configMap: {name: absent, optional: true}\n"
    mounts = "          volumeMounts: [{name: cfg, mountPath: /etc/cfg}]\n"
    rules = rules_of({"x.yaml": _pod(volumes=volumes, mounts=mounts)})
    assert "volume-ref-missing" not in rules


def test_projected_volume_reference(rules_of):
    volumes = """        - name: creds
          projected:
            sources:
              - secret: {name: absent}
              - configMap: {name: cfg}
"""
    mounts = "          volumeMounts: [{name: creds, mountPath: /etc/creds}]\n"
    rules = rules_of({"c.yaml": CONFIGMAP, "x.yaml": _pod(volumes=volumes, mounts=mounts)})
    assert "volume-ref-missing" in rules


def test_secret_volume_item_key(rules_of):
    secret = """apiVersion: v1
kind: Secret
metadata: {name: tls, namespace: app}
data: {tls.crt: eA==}
"""
    volumes = """        - name: tls
          secret:
            secretName: tls
            items: [{key: tls.key, path: tls.key}]
"""
    mounts = "          volumeMounts: [{name: tls, mountPath: /tls}]\n"
    rules = rules_of({"s.yaml": secret, "x.yaml": _pod(volumes=volumes, mounts=mounts)})
    assert "volume-key-missing" in rules


def test_env_duplicate_within_container(rules_of):
    env = """          env:
            - {name: LOG_LEVEL, value: info}
            - {name: LOG_LEVEL, value: debug}
"""
    assert "env-name-duplicate" in rules_of({"x.yaml": _pod(env)})


def test_same_env_name_in_two_containers_is_fine(rules_of):
    text = deployment("""        - name: a
          image: "nginx:1.25.3@sha256:5555555555555555555555555555555555555555555555555555555555555555"
          env: [{name: LOG_LEVEL, value: info}]
        - name: b
          image: "nginx:1.25.3@sha256:6666666666666666666666666666666666666666666666666666666666666666"
          env: [{name: LOG_LEVEL, value: info}]
""")
    assert "env-name-duplicate" not in rules_of({"x.yaml": text})


def test_literal_secret_is_block(audit_of):
    env = """          env:
            - {name: API_TOKEN, value: abcdef123456}
"""
    result = audit_of({"x.yaml": _pod(env)})
    blocks = [f for f in result.findings if f.rule == "literal-secret"]
    assert blocks and blocks[0].severity == "block"


def test_secret_like_name_from_configmap_is_fine(rules_of):
    env = """          env:
            - name: API_TOKEN
              valueFrom: {configMapKeyRef: {name: cfg, key: LOG_LEVEL}}
"""
    assert "literal-secret" not in rules_of({"c.yaml": CONFIGMAP, "x.yaml": _pod(env)})


def test_plain_env_value_is_not_secret(rules_of):
    env = """          env:
            - {name: LOG_LEVEL, value: debug}
"""
    assert "literal-secret" not in rules_of({"x.yaml": _pod(env)})


def test_config_report_marks_missing(audit_of):
    from k8s_guard.report import render_config
    env = """          env:
            - name: LOG_LEVEL
              valueFrom: {configMapKeyRef: {name: absent, key: LOG_LEVEL}}
"""
    text = render_config(audit_of({"x.yaml": _pod(env)}))
    assert "없음" in text and "ConfigMap" in text
