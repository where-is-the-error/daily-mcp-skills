"""규칙 62종이 정말로 '걸리는지' 한 번씩 확인한다.

문서에만 있는 규칙은 없는 규칙이다. 규칙마다 작은 워크플로 하나를 붙여 두고,
그 워크플로에서 그 규칙이 실제로 나오는지 센다. 새 규칙을 넣고 여기에 예를
안 붙이면 이 테스트가 먼저 실패한다.
"""

from __future__ import annotations

import pytest

from ci_guard import rules as rulesmod

from conftest import ids, result

BASE = """
on: push
jobs:
  build:
    runs-on: ubntu-latestt
    steps:
      - run: echo hi
"""

SAMPLES: dict[str, str] = {
    "pr-target": """
on: pull_request_target
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: echo hi
""",
    "pr-target-secrets": """
on: pull_request_target
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: echo ${{ secrets.DEPLOY_KEY }}
""",
    "pr-target-head": """
on: pull_request_target
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - uses: actions/checkout@v4
        with:
          ref: ${{ github.event.pull_request.head.sha }}
""",
    "workflow-run-chain": """
on:
  workflow_run:
    workflows: [CI]
    types: [completed]
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: echo done
""",
    "issue-comment-shell": """
on: issue_comment
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: echo hi
""",
    "deploy-no-concurrency": """
on: push
jobs:
  deploy:
    name: Deploy to prod
    runs-on: ubntu-latestt
    steps:
      - run: ./deploy.sh
""",
    "unknown-trigger": """
on: pull-request
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: echo hi
""",
    "permissions-missing": BASE,
    "permissions-write-all": """
on: push
permissions: write-all
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: echo hi
""",
    "permissions-unknown-scope": """
on: push
permissions:
  contnets: read
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: echo hi
""",
    "permissions-invalid-value": """
on: push
permissions:
  contents: rw
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: echo hi
""",
    "permission-typo": """
on: push
permission:
  contents: read
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: echo hi
""",
    "contents-write-on-pr": """
on: pull_request
permissions:
  contents: write
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: echo hi
""",
    "id-token-unused": """
on: push
permissions:
  id-token: write
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: echo hi
""",
    "actions-write-on-pr": """
on: pull_request
permissions:
  actions: write
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: echo hi
""",
    "unpinned-tag": """
on: push
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - uses: actions/checkout@v4
""",
    "unpinned-branch": """
on: push
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - uses: actions/checkout@main
""",
    "unpinned-docker": """
on: push
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - uses: docker://alpine:3.19
""",
    "docker-latest": """
on: push
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - uses: docker://alpine
""",
    "unknown-owner": """
on: push
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - uses: some-org/some-action@v1
""",
    "typosquat": """
on: push
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - uses: actons/checkout@v4
""",
    "local-action-missing": """
on: push
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - uses: ./tools/missing
""",
    "reusable-mutable": """
on: push
jobs:
  a:
    uses: org/repo/.github/workflows/ci.yml@main
""",
    "action-version-drift": """
on: push
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - uses: actions/checkout@v4
      - uses: actions/checkout@v3
""",
    "deprecated-action": """
on: push
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - uses: actions/checkout@v2
""",
    "uses-expression": """
on: push
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - uses: actions/checkout@${{ github.ref }}
""",
    "uses-invalid": """
on: push
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - uses: actions/checkout
""",
    "inject-title": """
on: pull_request
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: echo "${{ github.event.pull_request.title }}"
""",
    "inject-body": """
on: issue_comment
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: echo "${{ github.event.comment.body }}"
""",
    "inject-branch": """
on: pull_request
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: git checkout ${{ github.head_ref }}
""",
    "inject-dispatch": """
on: repository_dispatch
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: echo "${{ github.event.client_payload.name }}"
""",
    "inject-inputs": """
on: workflow_dispatch
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: echo "${{ inputs.name }}"
""",
    "inject-matrix": """
on: pull_request
jobs:
  a:
    runs-on: ubntu-latestt
    strategy:
      matrix:
        target: ${{ fromJson(github.event.pull_request.title) }}
    steps:
      - run: echo "${{ matrix.target }}"
""",
    "inject-output": """
on: push
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - id: one
        run: echo "name=x" >> $GITHUB_OUTPUT
      - run: echo "${{ steps.one.outputs.name }}"
""",
    "inject-unquoted": """
on: workflow_dispatch
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: echo ${{ inputs.name }}
""",
    "inject-env-file": """
on: pull_request
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: echo "TITLE=${{ github.event.pull_request.title }}" >> $GITHUB_ENV
""",
    "eval-untrusted": """
on: pull_request
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: eval "echo ${{ github.event.pull_request.title }}"
""",
    "env-taint": """
on: pull_request
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - env:
          TITLE: ${{ github.event.pull_request.title }}
        run: echo $TITLE
""",
    "curl-pipe-shell": """
on: push
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: curl -sSL https://example.com/install.sh | bash
""",
    "secret-echo": """
on: push
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: echo ${{ secrets.DEPLOY_KEY }}
""",
    "trace-with-secrets": """
on: push
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: |
          set -x
          curl -H "Authorization: ${{ secrets.TOKEN }}" https://example.com
""",
    "pipefail-missing": """
on: push
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: curl -sSL https://example.com/x.tar.gz | tar tz
""",
    "continue-on-error-deploy": """
on: push
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - name: Deploy to production
        continue-on-error: true
        run: ./deploy.sh
""",
    "secrets-inherit": """
on: push
jobs:
  a:
    uses: org/repo/.github/workflows/ci.yml@0123456789abcdef0123456789abcdef01234567
    secrets: inherit
""",
    "secret-in-if": """
on: push
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - if: ${{ secrets.TOKEN != '' }}
        run: echo ok
""",
    "hardcoded-credential": """
on: push
env:
  TOKEN: ghp_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: echo hi
""",
    "private-key-literal": """
on: push
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: |
          echo "-----BEGIN RSA PRIVATE KEY-----" > key.pem
""",
    "secrets-in-pr": """
on: pull_request
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: echo ${{ secrets.TOKEN }}
""",
    "overprovisioned-secrets": """
on: push
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - env:
          ALL: ${{ toJSON(secrets) }}
        run: echo done
""",
    "artifact-git": """
on: push
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - uses: actions/checkout@v4
      - uses: actions/upload-artifact@v4
        with:
          name: build
          path: .
""",
    "checkout-persist": """
on: pull_request
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - uses: actions/checkout@v4
""",
    "cache-in-pr-target": """
on: pull_request_target
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - uses: actions/cache@v4
        with:
          path: ~/.npm
          key: npm
""",
    "artifact-name-expr": """
on: pull_request
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - uses: actions/upload-artifact@v4
        with:
          name: ${{ github.event.pull_request.title }}
          path: out
""",
    "self-hosted": """
on: push
jobs:
  a:
    runs-on: [self-hosted, linux]
    steps:
      - run: echo hi
""",
    "runs-on-unknown": """
on: push
jobs:
  a:
    runs-on: ubntu-latest
    steps:
      - run: echo hi
""",
    "timeout-missing": BASE,
    "unparsable": """
on: [push
jobs:
""",
    "duplicate-key": """
on: push
permissions:
  contents: read
permissions:
  contents: write
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: echo hi
""",
    "multi-document": """
on: push
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - run: echo hi
---
on: push
""",
    "empty-workflow": """
on: push
jobs: {}
""",
    "needs-unknown": """
on: push
jobs:
  a:
    needs: build
    runs-on: ubntu-latestt
    steps:
      - run: echo hi
""",
    "duplicate-step-id": """
on: push
jobs:
  a:
    runs-on: ubntu-latestt
    steps:
      - id: one
        run: echo 1
      - id: one
        run: echo 2
""",
}


def test_every_rule_has_a_sample():
    missing = [rule.id for rule in rulesmod.CATALOG if rule.id not in SAMPLES]
    assert not missing, f"예가 없는 규칙: {missing}"


def test_no_sample_for_unknown_rule():
    known = {rule.id for rule in rulesmod.CATALOG}
    extra = [rid for rid in SAMPLES if rid not in known]
    assert not extra, f"카탈로그에 없는 규칙의 예: {extra}"


@pytest.mark.parametrize("rule_id", sorted(SAMPLES))
def test_sample_triggers_its_rule(rule_id: str, repo):
    text = SAMPLES[rule_id]
    audit = result(text, root=repo)
    assert rule_id in ids(audit), f"{rule_id} 가 안 걸렸습니다: {sorted(ids(audit))}"
