"""보안 — privileged·root·hostNetwork·capabilities·seccomp."""

from __future__ import annotations

from conftest import deployment

HARDENED_POD = """      securityContext:
        runAsNonRoot: true
        runAsUser: 1000
        seccompProfile: {type: RuntimeDefault}
"""

HARDENED_CONTAINER = """          securityContext:
            allowPrivilegeEscalation: false
            readOnlyRootFilesystem: true
            capabilities: {drop: [ALL]}
"""


def _pod(pod_sc: str = "", container_sc: str = "", image: str = "nginx:1.25.3",
         name: str = "web") -> str:
    return deployment(f"""        - name: {name}
          image: "{image}"
          resources:
            requests: {{cpu: 100m, memory: 128Mi}}
            limits: {{cpu: 100m, memory: 128Mi}}
          readinessProbe: {{httpGet: {{path: /ready, port: 8080}}}}
          livenessProbe: {{httpGet: {{path: /live, port: 8080}}}}
{container_sc}""", extra=pod_sc)


def test_fully_hardened_has_no_security_findings(rules_of):
    rules = rules_of({"x.yaml": _pod(HARDENED_POD, HARDENED_CONTAINER)})
    assert not rules & {"privileged", "privilege-escalation", "run-as-root", "caps-no-drop",
                        "read-only-root-fs", "seccomp-missing"}


def test_pod_level_run_as_non_root_is_enough(rules_of):
    assert "run-as-root" not in rules_of({"x.yaml": _pod(HARDENED_POD)})


def test_run_as_user_zero_is_root(rules_of):
    pod_sc = """      securityContext:
        runAsUser: 0
        seccompProfile: {type: RuntimeDefault}
"""
    assert "run-as-root" in rules_of({"x.yaml": _pod(pod_sc)})


def test_drop_all_is_case_insensitive(rules_of):
    sc = """          securityContext:
            capabilities: {drop: [all]}
"""
    assert "caps-no-drop" not in rules_of({"x.yaml": _pod(HARDENED_POD, sc)})


def test_container_seccomp_profile_is_enough(rules_of):
    sc = """          securityContext:
            seccompProfile: {type: Localhost, localhostProfile: profiles/web.json}
"""
    assert "seccomp-missing" not in rules_of({"x.yaml": _pod("", sc)})


def test_privileged_init_container_is_flagged(rules_of):
    text = deployment("""        - name: web
          image: "nginx:1.25.3"
      initContainers:
        - name: setup
          image: "busybox:1.36"
          securityContext: {privileged: true}
""")
    assert "privileged" in rules_of({"x.yaml": text})


def test_read_only_root_fs_per_container(rules_of):
    text = deployment("""        - name: a
          image: "nginx:1.25.3"
          securityContext: {readOnlyRootFilesystem: true}
        - name: b
          image: "nginx:1.25.3"
""")
    assert "read-only-root-fs" in rules_of({"x.yaml": text})


def test_host_pid_and_ipc(rules_of):
    text = deployment("        - {name: web, image: 'nginx:1.25.3'}\n", extra="      hostIPC: true\n")
    assert "host-pid-ipc" in rules_of({"x.yaml": text})


def test_security_report_mentions_container(audit_of):
    from k8s_guard.report import render_security
    text = render_security(audit_of({"x.yaml": _pod(HARDENED_POD, HARDENED_CONTAINER)}))
    assert "privileged False" in text and "drop ['ALL']" in text
