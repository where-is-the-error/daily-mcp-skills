"""규칙 53종 — 하나도 빠짐없이 '걸리는 예'를 짝지어 둔다."""

from __future__ import annotations

import pytest

from conftest import findings, hits, run
from env_guard.rules import AREAS, RULES

SECRET = "sk_live_51H8xQ2abcdef"

# 규칙 하나에 걸리는 최소 예 — 이 표에 없는 규칙이 있으면 아래 TestCatalog 가 실패한다.
CASES: dict[str, dict] = {
    # 문법
    "dotenv-export-prefix": {"files": {".env.example": "export A=1\n"}},
    "dotenv-space-around-equals": {"files": {".env.example": "A = 1\n"}},
    "dotenv-inline-comment": {"files": {".env.example": "A=1 # 설명\n"}},
    "dotenv-single-quote-literal": {"files": {".env.example": "A='${B}'\nB=1\n"}},
    "dotenv-multiline": {"files": {".env.example": "A=one\\\ntwo\n"}},
    "dotenv-duplicate-key": {"files": {".env.example": "A=1\nA=2\n"}},
    "dotenv-empty-value": {"files": {".env.example": "A=\n"}},
    "dotenv-lowercase-key": {"files": {".env.example": "db_url=1\n"}},
    "dotenv-invalid-key": {"files": {".env.example": "MY-KEY=1\n"}},
    "dotenv-crlf": {"files": {".env.example": "A=1\r\nB=2\r\n"}},
    "dotenv-bom": {"files": {".env.example": "\ufeffA=1\n"}},
    "dotenv-undefined-expansion": {"files": {".env.example": "A=${NOPE}\n"}},
    "dotenv-bare-key": {"files": {".env.example": "SENTRY_DSN\n"}},

    # 계약
    "key-used-not-declared": {"files": {"app.py": 'import os\nX = os.environ["DATABASE_URL"]\n'}},
    "key-declared-not-used": {"files": {".env.example": "NEVER_READ=1\n"}},
    "key-required-but-empty": {"files": {".env.example": "DATABASE_URL=\n",
                                        "app.py": 'import os\nos.environ["DATABASE_URL"]\n'}},
    "key-default-mismatch": {"files": {".env.example": "MODE=dev\n", ".env": "MODE=prod\n"}},
    "key-only-in-local-env": {"files": {".env.example": "A=1\n", ".env": "A=1\nB=2\n"}},
    "no-example-file": {"files": {"app.py": 'import os\nos.getenv("A")\n'}},
    "example-value-real-secret": {"files": {".env.example": f"STRIPE_SECRET_KEY={SECRET}\n"}},
    "example-url-credentials": {"files": {".env.example": "DATABASE_URL=postgres://admin:hunter2@db:5432/x\n"}},
    "key-case-drift": {"files": {".env.example": "DB_URL=1\nDB_url=2\n"}},
    "key-alias-cluster": {"files": {".env.example": "DB_HOST=a\nDATABASE_HOST=a\nPOSTGRES_HOST=a\n"}},
    "example-thin-docs": {"files": {".env.example": "A=\nB=\nC=\nD=1\nE=1\nF=1\n"}},

    # 비밀
    "public-prefix-secret": {"files": {".env.example": "VITE_API_SECRET=your-key\n"}},
    "code-fallback-secret": {"files": {"app.py": f'import os\nK = os.getenv("API_KEY", "{SECRET}")\n'}},
    "compose-hardcoded-secret": {"files": {"docker-compose.yml":
                                           f"services:\n  api:\n    environment:\n      STRIPE_SECRET_KEY: {SECRET}\n"}},
    "secret-in-configmap": {"files": {"cm.yaml": f"kind: ConfigMap\nmetadata:\n  name: c\ndata:\n  API_KEY: {SECRET}\n"}},
    "k8s-stringdata-plaintext": {"files": {"s.yaml": "kind: Secret\nmetadata:\n  name: s\nstringData:\n  pw: hunter2\n"}},
    "code-literal-secret": {"files": {"app.py": f'api_secret = "{SECRET}"\n'}},
    "env-dump": {"files": {"app.py": "import os\nprint(os.environ)\n"}},
    "dockerfile-env-secret": {"files": {"Dockerfile": "FROM x\nENV JWT_SECRET=supersecret123\n"}},
    "dockerfile-arg-secret": {"files": {"Dockerfile": "FROM x\nARG NPM_TOKEN=npm_9xQ2abcdEFGH\n"}},
    "ci-echo-secret": {"files": {".github/workflows/d.yml":
                                 "jobs:\n  a:\n    env:\n      DEPLOY_TOKEN: ${{ secrets.DEPLOY_TOKEN }}\n"
                                 "    steps:\n      - run: echo $DEPLOY_TOKEN\n"}},
    "url-credentials": {"files": {"docker-compose.yml":
                                  "services:\n  db:\n    environment:\n      DATABASE_URL: postgres://admin:hunter2@db:5432/x\n"}},
    "store-token-in-env": {"files": {".env": "INFISICAL_TOKEN=abc123\n"}},

    # 배포
    "env-not-gitignored": {"files": {".env": "A=1\n", ".gitignore": "node_modules/\n"}},
    "env-tracked-in-git": {"files": {".env": "A=1\n"}, "git": True},
    "compose-interpolation-undeclared": {"files": {"docker-compose.yml":
                                                   "services:\n  api:\n    environment:\n      DB_PASSWORD: ${DB_PASSWORD}\n"}},
    "compose-env-file-missing": {"files": {"docker-compose.yml":
                                           "services:\n  api:\n    env_file: .env.prod\n"}},
    "k8s-envfrom-target-missing": {"files": {"d.yaml":
                                             "kind: Deployment\nmetadata:\n  name: a\nspec:\n  template:\n    spec:\n"
                                             "      containers:\n        - name: a\n          envFrom:\n"
                                             "            - configMapRef:\n                name: missing\n"}},
    "k8s-secretref-key-missing": {"files": {
        "s.yaml": "kind: Secret\nmetadata:\n  name: app-secret\ndata:\n  url: abc\n",
        "d.yaml": "kind: Deployment\nmetadata:\n  name: a\nspec:\n  template:\n    spec:\n      containers:\n"
                  "        - name: a\n          env:\n            - name: DATABASE_URL\n              valueFrom:\n"
                  "                secretKeyRef:\n                  name: app-secret\n                  key: missing\n"}},
    "k8s-configmapref-key-missing": {"files": {
        "cm.yaml": "kind: ConfigMap\nmetadata:\n  name: cfg\ndata:\n  DB_HOST: db\n",
        "d.yaml": "kind: Deployment\nmetadata:\n  name: a\nspec:\n  template:\n    spec:\n      containers:\n"
                  "        - name: a\n          env:\n            - name: DB_PORT\n              valueFrom:\n"
                  "                configMapKeyRef:\n                  name: cfg\n                  key: DB_PORT\n"}},
    "k8s-secretref-missing": {"files": {
        "d.yaml": "kind: Deployment\nmetadata:\n  name: a\nspec:\n  template:\n    spec:\n      containers:\n"
                  "        - name: a\n          env:\n            - name: DATABASE_URL\n              valueFrom:\n"
                  "                secretKeyRef:\n                  name: nope\n                  key: url\n"}},
    "required-at-import": {"files": {"app.py": 'import os\nDATABASE_URL = os.environ["DATABASE_URL"]\n'}},
    "dockerfile-env-not-documented": {"files": {
        "Dockerfile": "FROM x\nENV API_PORT=8000\n",
        "app.py": 'import os\nPORT = os.environ["API_PORT"]\n'}},
    "prod-env-missing-key": {"env": "production", "files": {
        ".env.example": "DATABASE_URL=x\nJWT_SECRET=y\n",
        ".env.production": "DATABASE_URL=x\n",
        "app.py": 'import os\nA = os.environ["DATABASE_URL"]\nB = os.environ["JWT_SECRET"]\n'}},
    "secret-in-workload-env": {"files": {
        "d.yaml": "kind: Deployment\nmetadata:\n  name: a\nspec:\n  template:\n    spec:\n      containers:\n"
                  "        - name: a\n          env:\n            - name: SMTP_PASSWORD\n              value: hunter2\n"}},

    # 저장소
    "store-inventory-has-values": {"store": {"source": "vault", "environment": "production",
                                             "keys": [{"key": "DATABASE_URL", "value": "postgres://a:b@c/d"}]}},
    "store-key-not-declared": {"store": {"source": "infisical", "environment": "production",
                                         "keys": ["EXTRA_KEY"]}},
    "declared-key-missing-in-store": {"files": {".env.example": "API_SECRET=your-value\n"},
                                      "store": {"source": "infisical", "environment": "production", "keys": []}},
    "store-environment-missing": {"env": "production",
                                  "store": {"source": "infisical", "environment": "staging", "keys": ["A"]}},
    "store-path-mismatch": {"store": {"source": "infisical", "environment": "production", "keys": [
        {"key": "DB_URL", "folder": "/a"}, {"key": "DB_URL", "folder": "/b"}]}},
}


class TestCoverage:
    def test_every_rule_has_a_case(self):
        missing = sorted(set(RULES) - set(CASES))
        assert not missing, f"예가 없는 규칙: {missing}"

    def test_no_case_for_unknown_rule(self):
        assert not sorted(set(CASES) - set(RULES))

    @pytest.mark.parametrize("rule_id", list(CASES))
    def test_case_triggers_rule(self, rule_id, tmp_path):
        case = CASES[rule_id]
        result = run(tmp_path, case.get("files", {}), store=case.get("store"), env=case.get("env"),
                     git=case.get("git", False))
        assert rule_id in hits(result), f"{rule_id} 가 걸리지 않았습니다: {sorted(hits(result))}"


class TestCatalog:
    def test_count(self):
        assert len(RULES) == 53

    @pytest.mark.parametrize("rule", list(RULES.values()), ids=lambda r: r.id)
    def test_rule_fields(self, rule):
        assert rule.severity in {"block", "warn", "info"}
        assert rule.area in AREAS
        assert rule.title and rule.why and rule.fix
        if rule.ref:
            assert rule.ref.startswith("https://")

    def test_ids_unique(self):
        assert len(set(RULES)) == len(RULES)

    def test_areas_covered(self):
        assert {r.area for r in RULES.values()} == set(AREAS)


class TestNegatives:
    def test_clean_project_has_no_findings(self, tmp_path):
        files = {
            ".env.example": "DATABASE_URL=postgres://user:password@localhost:5432/x\nAPI_KEY=your-api-key\n",
            ".env": "DATABASE_URL=postgres://user:password@localhost:5432/x\nAPI_KEY=local-dev-value\n",
            ".gitignore": ".env\n.env.*\n!.env.example\n",
            "app.py": "import os\n\ndef cfg():\n    return os.environ['DATABASE_URL']\n",
        }
        result = run(tmp_path, files)
        assert result.verdict == "통과", [(f.rule, f.message) for f in result.findings]
        assert result.counts["block"] == 0

    def test_placeholder_secret_not_flagged(self, tmp_path):
        result = run(tmp_path, {".env.example": "API_KEY=your-api-key\n"})
        assert "example-value-real-secret" not in hits(result)

    def test_publishable_public_key_allowed(self, tmp_path):
        result = run(tmp_path, {".env.example": "NEXT_PUBLIC_STRIPE_PUBLISHABLE_KEY=your-pk\n"})
        assert "public-prefix-secret" not in hits(result)

    def test_local_env_url_credentials_allowed(self, tmp_path):
        result = run(tmp_path, {".env": "DATABASE_URL=postgres://admin:hunter2@db/x\n",
                                ".gitignore": ".env\n"})
        assert "url-credentials" not in hits(result)

    def test_function_scope_not_import_time(self, tmp_path):
        result = run(tmp_path, {"app.py": 'import os\ndef f():\n    return os.environ["A"]\n'})
        assert "required-at-import" not in hits(result)

    def test_interpolation_not_hardcoded_secret(self, tmp_path):
        result = run(tmp_path, {"docker-compose.yml":
                                "services:\n  a:\n    environment:\n      API_KEY: ${API_KEY}\n"})
        assert "compose-hardcoded-secret" not in hits(result)


class TestSpecifics:
    def test_export_message_names_key(self, tmp_path):
        result = run(tmp_path, {".env.example": "export DATABASE_URL=1\n"})
        assert "DATABASE_URL" in findings(result, "dotenv-export-prefix")[0].message

    def test_duplicate_reports_last_line(self, tmp_path):
        result = run(tmp_path, {".env.example": "A=1\nA=2\n"})
        assert findings(result, "dotenv-duplicate-key")[0].line == 2

    def test_public_prefix_names_bundle(self, tmp_path):
        result = run(tmp_path, {".env.example": "NEXT_PUBLIC_STRIPE_SECRET_KEY=your-key\n"})
        assert "클라이언트 번들" in findings(result, "public-prefix-secret")[0].message

    def test_fallback_secret_masked(self, tmp_path):
        result = run(tmp_path, {"app.py": f'import os\nK = os.getenv("API_KEY", "{SECRET}")\n'})
        msg = findings(result, "code-fallback-secret")[0].message
        assert SECRET not in msg and "가림" in msg

    def test_secret_value_never_in_findings(self, tmp_path):
        result = run(tmp_path, {"docker-compose.yml":
                                f"services:\n  a:\n    environment:\n      API_KEY: {SECRET}\n"})
        assert all(SECRET not in f.message for f in result.findings)

    def test_required_key_reads_hard(self, tmp_path):
        result = run(tmp_path, {"app.py": 'import os\nos.environ["A"]\n'})
        assert "A" in result.required

    def test_unused_lists_example_keys(self, tmp_path):
        result = run(tmp_path, {".env.example": "A=1\nB=2\n", "app.py": 'import os\nos.getenv("A")\n'})
        assert "B" in result.unused

    def test_missing_lists_undocumented(self, tmp_path):
        result = run(tmp_path, {"app.py": 'import os\nos.getenv("A")\nos.getenv("B")\n'})
        assert set(result.missing) == {"A", "B"}

    def test_git_tracked_env(self, tmp_path):
        result = run(tmp_path, {".env": "A=1\n", ".gitignore": ".env\n"}, git=False)
        assert "env-tracked-in-git" not in hits(result)

    def test_prod_env_key_present_no_finding(self, tmp_path):
        result = run(tmp_path, {
            ".env.example": "A=1\n", ".env.production": "A=1\n",
            "app.py": 'import os\nos.environ["A"]\n'}, env="production")
        assert "prod-env-missing-key" not in hits(result)
