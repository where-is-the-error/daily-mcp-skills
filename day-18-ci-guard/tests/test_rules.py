"""규칙 — 걸려야 할 때 걸리고, 걸리지 말아야 할 때 안 걸리는지."""

from __future__ import annotations

from ci_guard import rules

from conftest import finding, ids, result, severities

HEAD = "on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n"


def one(step: str, trigger: str = "push", extra: str = "") -> str:
    return f"on: {trigger}\n{extra}jobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n{step}"


class TestTriggerRules:
    def test_pr_target_is_block(self):
        audit = result("on: pull_request_target\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n")
        assert severities(audit, "pr-target") == ["block"]

    def test_pull_request_is_not_pr_target(self):
        audit = result(one("      - run: echo hi", trigger="pull_request"))
        assert "pr-target" not in ids(audit)

    def test_pr_target_without_secrets(self):
        audit = result(one("      - run: echo hi", trigger="pull_request_target"))
        assert "pr-target" in ids(audit)
        assert "pr-target-secrets" not in ids(audit)

    def test_pr_target_head_ref(self):
        text = one("      - uses: actions/checkout@v4\n        with:\n          ref: ${{ github.event.pull_request.head.sha }}",
                   trigger="pull_request_target")
        assert "pr-target-head" in ids(result(text))

    def test_pr_target_base_ref_is_fine(self):
        text = one("      - uses: actions/checkout@v4\n        with:\n          ref: ${{ github.base_ref }}",
                   trigger="pull_request_target")
        assert "pr-target-head" not in ids(result(text))

    def test_workflow_run_chain(self):
        text = "on:\n  workflow_run:\n    workflows: [CI]\n    types: [completed]\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"
        assert "workflow-run-chain" in ids(result(text))

    def test_issue_comment_without_run_is_quiet(self):
        text = "on: issue_comment\njobs:\n  a:\n    uses: org/repo/.github/workflows/x.yml@0123456789abcdef0123456789abcdef01234567\n"
        assert "issue-comment-shell" not in ids(result(text))

    def test_deploy_without_concurrency(self):
        text = "on: push\njobs:\n  deploy:\n    name: Deploy\n    runs-on: ubuntu-latest\n    steps:\n      - run: ./go.sh\n"
        assert "deploy-no-concurrency" in ids(result(text))

    def test_deploy_with_concurrency(self):
        text = "on: push\nconcurrency: deploy\njobs:\n  deploy:\n    name: Deploy\n    runs-on: ubuntu-latest\n    steps:\n      - run: ./go.sh\n"
        assert "deploy-no-concurrency" not in ids(result(text))

    def test_unknown_trigger_typo(self):
        audit = result(one("      - run: echo hi", trigger="pull-request"))
        assert "unknown-trigger" in ids(audit)
        assert "오타" in finding(audit, "unknown-trigger").detail


class TestPermissionRules:
    def test_missing_permissions(self):
        assert "permissions-missing" in ids(result(HEAD + "      - run: echo hi\n"))

    def test_present_permissions(self):
        text = "on: push\npermissions:\n  contents: read\n" + HEAD.split("\n", 1)[1] + "      - run: echo hi\n"
        assert "permissions-missing" not in ids(result(text))

    def test_job_level_permissions_counts(self):
        text = "on: push\njobs:\n  a:\n    permissions:\n      contents: read\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"
        assert "permissions-missing" not in ids(result(text))

    def test_write_all_is_block(self):
        text = "on: push\npermissions: write-all\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"
        assert severities(result(text), "permissions-write-all") == ["block"]

    def test_read_all_is_not_flagged(self):
        text = "on: push\npermissions: read-all\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"
        assert "permissions-invalid-value" not in ids(result(text))

    def test_scope_typo(self):
        text = "on: push\npermissions:\n  contnets: read\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"
        assert "permissions-unknown-scope" in ids(result(text))

    def test_invalid_value(self):
        text = "on: push\npermissions:\n  contents: rw\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"
        assert "permissions-invalid-value" in ids(result(text))

    def test_expression_value_is_allowed(self):
        text = "on: push\npermissions:\n  contents: ${{ inputs.level }}\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"
        assert "permissions-invalid-value" not in ids(result(text))

    def test_permissions_key_typo(self):
        text = "on: push\npermission:\n  contents: read\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"
        assert "permission-typo" in ids(result(text))

    def test_contents_write_on_pull_request(self):
        text = "on: pull_request\npermissions:\n  contents: write\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"
        assert "contents-write-on-pr" in ids(result(text))

    def test_contents_write_on_push_is_fine(self):
        text = "on: push\npermissions:\n  contents: write\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"
        assert "contents-write-on-pr" not in ids(result(text))

    def test_id_token_with_oidc_is_fine(self):
        text = ("on: push\npermissions:\n  id-token: write\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n"
                "      - uses: aws-actions/configure-aws-credentials@0123456789abcdef0123456789abcdef01234567\n")
        assert "id-token-unused" not in ids(result(text))

    def test_id_token_without_oidc(self):
        text = "on: push\npermissions:\n  id-token: write\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"
        assert "id-token-unused" in ids(result(text))

    def test_actions_write_on_pr(self):
        text = "on: pull_request\npermissions:\n  actions: write\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"
        assert "actions-write-on-pr" in ids(result(text))

    def test_job_level_write_scope_detected(self):
        text = ("on: pull_request\njobs:\n  a:\n    permissions:\n      contents: write\n"
                "    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n")
        assert "contents-write-on-pr" in ids(result(text))


class TestSupplyRules:
    def test_tag_is_warn(self):
        audit = result(one("      - uses: actions/checkout@v4"))
        assert severities(audit, "unpinned-tag") == ["warn"]

    def test_sha_is_quiet(self):
        audit = result(one("      - uses: actions/checkout@0123456789abcdef0123456789abcdef01234567"))
        assert "unpinned-tag" not in ids(audit)
        assert "unpinned-branch" not in ids(audit)

    def test_branch(self):
        assert "unpinned-branch" in ids(result(one("      - uses: actions/checkout@main")))

    def test_short_sha(self):
        assert "unpinned-branch" in ids(result(one("      - uses: actions/checkout@0123456")))

    def test_allow_unpinned_option(self):
        audit = result(one("      - uses: actions/checkout@v4"), allow_unpinned=("actions/checkout",))
        assert "unpinned-tag" not in ids(audit)

    def test_ignore_option(self):
        audit = result(one("      - uses: actions/checkout@v4"), ignore=("unpinned-tag",))
        assert "unpinned-tag" not in ids(audit)

    def test_docker_tag(self):
        assert "unpinned-docker" in ids(result(one("      - uses: docker://alpine:3.19")))

    def test_docker_digest_is_quiet(self):
        audit = result(one("      - uses: docker://alpine@sha256:" + "a" * 64))
        assert "unpinned-docker" not in ids(audit)

    def test_docker_latest(self):
        assert "docker-latest" in ids(result(one("      - uses: docker://alpine")))

    def test_unknown_owner_is_info(self):
        audit = result(one("      - uses: acme/deploy@v1"))
        assert severities(audit, "unknown-owner") == ["info"]

    def test_official_owner_is_quiet(self):
        audit = result(one("      - uses: actions/checkout@v4"))
        assert "unknown-owner" not in ids(audit)

    def test_typosquat_is_block(self):
        audit = result(one("      - uses: actons/checkout@v4"))
        assert severities(audit, "typosquat") == ["block"]

    def test_local_action_exists(self, repo):
        text = one("      - uses: ./tools/hello")
        assert "local-action-missing" not in ids(result(text, root=repo))

    def test_local_action_missing(self, repo):
        text = one("      - uses: ./tools/nope")
        assert "local-action-missing" in ids(result(text, root=repo))

    def test_local_action_without_root_is_quiet(self):
        assert "local-action-missing" not in ids(result(one("      - uses: ./tools/nope")))

    def test_reusable_mutable(self):
        text = "on: push\njobs:\n  a:\n    uses: org/repo/.github/workflows/ci.yml@main\n"
        assert "reusable-mutable" in ids(result(text))

    def test_reusable_sha_is_quiet(self):
        text = ("on: push\njobs:\n  a:\n    uses: org/repo/.github/workflows/ci.yml@"
                "0123456789abcdef0123456789abcdef01234567\n")
        assert "reusable-mutable" not in ids(result(text))

    def test_version_drift(self):
        audit = result(one("      - uses: actions/checkout@v4\n      - uses: actions/checkout@v3"))
        assert "action-version-drift" in ids(audit)

    def test_no_drift(self):
        audit = result(one("      - uses: actions/checkout@v4\n      - uses: actions/checkout@v4"))
        assert "action-version-drift" not in ids(audit)

    def test_deprecated_major(self):
        assert "deprecated-action" in ids(result(one("      - uses: actions/checkout@v2")))

    def test_current_major_is_quiet(self):
        assert "deprecated-action" not in ids(result(one("      - uses: actions/checkout@v4")))

    def test_uses_expression(self):
        assert "uses-expression" in ids(result(one("      - uses: actions/checkout@${{ github.ref }}")))

    def test_uses_invalid(self):
        assert "uses-invalid" in ids(result(one("      - uses: actions/checkout")))


class TestInjectionRules:
    def test_title_in_double_quotes(self):
        audit = result(one('      - run: echo "${{ github.event.pull_request.title }}"'))
        assert severities(audit, "inject-title") == ["block"]

    def test_title_in_single_quotes_is_fine(self):
        audit = result(one("      - run: echo '${{ github.event.pull_request.title }}'"))
        assert "inject-title" not in ids(audit)

    def test_title_via_env_is_fine(self):
        text = one("      - env:\n          TITLE: ${{ github.event.pull_request.title }}\n        run: echo \"$TITLE\"")
        audit = result(text)
        assert "inject-title" not in ids(audit)
        assert "env-taint" not in ids(audit)

    def test_body(self):
        assert "inject-body" in ids(result(one('      - run: echo "${{ github.event.comment.body }}"')))

    def test_branch(self):
        assert "inject-branch" in ids(result(one("      - run: git checkout ${{ github.head_ref }}")))

    def test_dispatch_is_warn(self):
        audit = result(one('      - run: echo "${{ github.event.client_payload.x }}"'))
        assert severities(audit, "inject-dispatch") == ["warn"]

    def test_inputs(self):
        assert "inject-inputs" in ids(result(one('      - run: echo "${{ inputs.name }}"')))

    def test_matrix_from_event(self):
        text = ("on: pull_request\njobs:\n  a:\n    runs-on: ubuntu-latest\n    strategy:\n      matrix:\n"
                "        t: ${{ fromJson(github.event.pull_request.title) }}\n"
                "    steps:\n      - run: echo \"${{ matrix.t }}\"\n")
        assert "inject-matrix" in ids(result(text))

    def test_static_matrix_is_quiet(self):
        text = ("on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    strategy:\n      matrix:\n        t: [x, y]\n"
                "    steps:\n      - run: echo \"${{ matrix.t }}\"\n")
        assert "inject-matrix" not in ids(result(text))

    def test_output(self):
        assert "inject-output" in ids(result(one('      - run: echo "${{ steps.build.outputs.x }}"')))

    def test_trusted_value_in_run_is_quiet(self):
        audit = result(one('      - run: echo "${{ github.sha }}"'))
        assert not (ids(audit) & {"inject-title", "inject-body", "inject-branch", "inject-output"})

    def test_env_file_sink(self):
        audit = result(one('      - run: echo "T=${{ github.head_ref }}" >> $GITHUB_ENV'))
        assert "inject-env-file" in ids(audit)
        assert "inject-branch" not in ids(audit)

    def test_eval_sink(self):
        audit = result(one('      - run: eval "${{ github.head_ref }}"'))
        assert "eval-untrusted" in ids(audit)

    def test_eval_without_untrusted_is_quiet(self):
        audit = result(one('      - run: eval "${{ github.sha }}"'))
        assert "eval-untrusted" not in ids(audit)

    def test_env_taint_unquoted(self):
        text = one("      - env:\n          T: ${{ github.head_ref }}\n        run: git checkout $T")
        assert "env-taint" in ids(result(text))

    def test_env_taint_quoted_is_fine(self):
        text = one("      - env:\n          T: ${{ github.head_ref }}\n        run: git checkout \"$T\"")
        assert "env-taint" not in ids(result(text))

    def test_unquoted_expression(self):
        assert "inject-unquoted" in ids(result(one("      - run: echo ${{ inputs.name }}")))

    def test_quoted_expression_is_not_unquoted(self):
        assert "inject-unquoted" not in ids(result(one('      - run: echo "${{ inputs.name }}"')))

    def test_shell_line_numbers(self):
        text = one('      - name: x\n        run: |\n          echo ok\n          echo "${{ github.head_ref }}"')
        item = finding(result(text), "inject-branch")
        assert item.line == 9


class TestShellRules:
    def test_curl_pipe(self):
        assert "curl-pipe-shell" in ids(result(one("      - run: curl -sSL https://x/i.sh | bash")))

    def test_secret_echo(self):
        assert "secret-echo" in ids(result(one("      - run: echo ${{ secrets.TOKEN }}")))

    def test_echo_without_secret(self):
        assert "secret-echo" not in ids(result(one("      - run: echo hello")))

    def test_set_x_with_secret(self):
        text = one("      - run: |\n          set -x\n          echo ${{ secrets.TOKEN }}")
        assert "trace-with-secrets" in ids(result(text))

    def test_set_x_without_secret(self):
        text = one("      - run: |\n          set -x\n          echo hi")
        assert "trace-with-secrets" not in ids(result(text))

    def test_pipefail_missing(self):
        assert "pipefail-missing" in ids(result(one("      - run: curl -sSL https://x | tar tz")))

    def test_pipefail_with_shell_bash(self):
        text = one("      - shell: bash\n        run: curl -sSL https://x | tar tz")
        assert "pipefail-missing" not in ids(result(text))

    def test_pipefail_with_set(self):
        text = one("      - run: |\n          set -o pipefail\n          curl -sSL https://x | tar tz")
        assert "pipefail-missing" not in ids(result(text))

    def test_continue_on_error_deploy(self):
        text = one("      - name: Deploy\n        continue-on-error: true\n        run: ./d.sh")
        assert "continue-on-error-deploy" in ids(result(text))

    def test_continue_on_error_test_is_fine(self):
        text = one("      - name: Lint\n        continue-on-error: true\n        run: ruff check")
        assert "continue-on-error-deploy" not in ids(result(text))


class TestSecretRules:
    def test_inherit(self):
        text = ("on: push\njobs:\n  a:\n    uses: org/repo/.github/workflows/ci.yml@"
                "0123456789abcdef0123456789abcdef01234567\n    secrets: inherit\n")
        assert "secrets-inherit" in ids(result(text))

    def test_secret_in_if(self):
        text = one("      - if: ${{ secrets.TOKEN != '' }}\n        run: echo ok")
        assert "secret-in-if" in ids(result(text))

    def test_hardcoded_token(self):
        text = "on: push\nenv:\n  T: ghp_abcdefghijklmnopqrstuvwxyz0123456789\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"
        item = finding(result(text), "hardcoded-credential")
        assert item.sample.startswith("ghp_ab")
        assert item.sample.endswith("89")

    def test_mask_hides_middle(self):
        text = "on: push\nenv:\n  T: ghp_abcdefghijklmnopqrstuvwxyz0123456789\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"
        assert "abcdefghij" not in finding(result(text), "hardcoded-credential").sample

    def test_private_key(self):
        text = one('      - run: echo "-----BEGIN OPENSSH PRIVATE KEY-----" > k')
        assert "private-key-literal" in ids(result(text))

    def test_secrets_in_pull_request(self):
        audit = result(one("      - run: echo ${{ secrets.TOKEN }}", trigger="pull_request"))
        assert "secrets-in-pr" in ids(audit)

    def test_secrets_in_push_is_quiet(self):
        audit = result(one("      - run: echo ${{ secrets.TOKEN }}", trigger="push"))
        assert "secrets-in-pr" not in ids(audit)

    def test_overprovisioned(self):
        text = one("      - env:\n          ALL: ${{ toJSON(secrets) }}\n        run: echo hi")
        assert "overprovisioned-secrets" in ids(result(text))


class TestArtifactAndCache:
    def test_artifact_git(self):
        text = one("      - uses: actions/checkout@v4\n      - uses: actions/upload-artifact@v4\n        with:\n          path: .")
        assert "artifact-git" in ids(result(text))

    def test_artifact_scoped_path_is_fine(self):
        text = one("      - uses: actions/checkout@v4\n      - uses: actions/upload-artifact@v4\n        with:\n          path: dist")
        assert "artifact-git" not in ids(result(text))

    def test_artifact_git_with_persist_false(self):
        text = one("      - uses: actions/checkout@v4\n        with:\n          persist-credentials: false\n"
                   "      - uses: actions/upload-artifact@v4\n        with:\n          path: .")
        assert "artifact-git" not in ids(result(text))

    def test_checkout_persist_on_pull_request(self):
        assert "checkout-persist" in ids(result(one("      - uses: actions/checkout@v4", trigger="pull_request")))

    def test_checkout_persist_on_push_is_quiet(self):
        assert "checkout-persist" not in ids(result(one("      - uses: actions/checkout@v4", trigger="push")))

    def test_checkout_with_persist_false(self):
        text = one("      - uses: actions/checkout@v4\n        with:\n          persist-credentials: false",
                   trigger="pull_request")
        assert "checkout-persist" not in ids(result(text))

    def test_cache_in_pr_target(self):
        text = one("      - uses: actions/cache@v4\n        with:\n          path: x\n          key: k",
                   trigger="pull_request_target")
        assert "cache-in-pr-target" in ids(result(text))

    def test_cache_in_push_is_quiet(self):
        text = one("      - uses: actions/cache@v4\n        with:\n          path: x\n          key: k")
        assert "cache-in-pr-target" not in ids(result(text))

    def test_artifact_name_expr(self):
        text = one("      - uses: actions/upload-artifact@v4\n        with:\n"
                   "          name: ${{ github.event.pull_request.title }}\n          path: out")
        assert "artifact-name-expr" in ids(result(text))


class TestRunnerRules:
    def test_self_hosted_warn(self):
        text = "on: push\njobs:\n  a:\n    runs-on: [self-hosted]\n    steps:\n      - run: echo hi\n"
        assert severities(result(text), "self-hosted") == ["warn"]

    def test_self_hosted_block_on_public(self):
        text = "on: push\njobs:\n  a:\n    runs-on: [self-hosted]\n    steps:\n      - run: echo hi\n"
        assert severities(result(text, public_repo=True), "self-hosted") == ["block"]

    def test_unknown_label(self):
        text = "on: push\njobs:\n  a:\n    runs-on: ubntu-latest\n    steps:\n      - run: echo hi\n"
        assert "runs-on-unknown" in ids(result(text))

    def test_expression_label_is_quiet(self):
        text = "on: push\njobs:\n  a:\n    runs-on: ${{ matrix.os }}\n    strategy:\n      matrix:\n        os: [ubuntu-latest]\n    steps:\n      - run: echo hi\n"
        assert "runs-on-unknown" not in ids(result(text))

    def test_timeout(self):
        text = "on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"
        assert "timeout-missing" in ids(result(text))

    def test_timeout_present(self):
        text = "on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n    steps:\n      - run: echo hi\n"
        assert "timeout-missing" not in ids(result(text))


class TestFormatRules:
    def test_needs_unknown(self):
        text = "on: push\njobs:\n  a:\n    needs: build\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"
        assert "needs-unknown" in ids(result(text))

    def test_duplicate_step_id(self):
        text = one("      - id: x\n        run: echo 1\n      - id: x\n        run: echo 2")
        assert "duplicate-step-id" in ids(result(text))

    def test_duplicate_key(self):
        text = "on: push\npermissions:\n  contents: read\npermissions: write-all\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"
        assert "duplicate-key" in ids(result(text))

    def test_multi_document(self):
        text = "on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n---\non: push\n"
        assert "multi-document" in ids(result(text))

    def test_empty_jobs(self):
        assert "empty-workflow" in ids(result("on: push\njobs: {}\n"))

    def test_unparsable(self):
        audit = result("on: [push\n")
        assert "unparsable" in ids(audit)
        assert audit.verdict == "보류"


class TestFindingsShape:
    def test_sorted_block_first(self):
        audit = result(one("      - uses: actions/checkout@v4\n      - run: echo \"${{ github.head_ref }}\""))
        severities_in_order = [f.severity for f in audit.findings]
        assert severities_in_order == sorted(severities_in_order, key=lambda s: rules.SEVERITY_ORDER[s])

    def test_duplicates_removed(self):
        text = one('      - run: |\n          echo "${{ github.head_ref }}"\n          echo "${{ github.head_ref }}"')
        assert severities(result(text), "inject-branch") == ["block"]

    def test_every_finding_has_line(self):
        audit = result(one("      - uses: actions/checkout@v4"))
        assert all(f.line >= 1 for f in audit.findings)

    def test_every_finding_has_where(self):
        audit = result(one("      - uses: actions/checkout@v4"))
        assert all(f.where for f in audit.findings)
