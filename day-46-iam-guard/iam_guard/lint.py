"""규칙 판정 — 정책 문서 하나를 읽고 걸리는 규칙을 모은다.

문서(doc) → 문장(stmt) → 액션(act) → 리소스(res) → 주체(prin) → 신뢰(trust)
→ 조건(cond) → 위험 조합(risk) 순서로 본다. 모르는 것은 통과로 바꾸지 않고
확인(hold)으로 남긴다 — 액션 표를 못 읽으면 액션 이름을 확인하지 못한 것이다.
"""

from __future__ import annotations

import re

from .actions import SENSITIVE_SERVICES, ActionDB, get_db, parse_pattern
from .arn import analyze_arn, parse_arn
from .conditions import check_key, check_value, parse_operator
from .finding import Finding
from .policy import (
    CONTEXT_LABEL,
    PRINCIPAL_TYPES,
    STATEMENT_KEYS,
    TRUST_ACTIONS,
    PolicyDoc,
    Statement,
    expand_actions_of,
)
from .rule_defs import BLOCK

SENSITIVE_READ = {
    "secretsmanager:getsecretvalue", "ssm:getparameter", "ssm:getparameters",
    "ssm:getparametersbypath", "kms:decrypt", "s3:getobject", "s3:getobjectversion",
    "dynamodb:getitem", "sqs:receivemessage", "sts:getfederationtoken",
}

IAM_ESCALATION = {
    "iam:createpolicyversion", "iam:setdefaultpolicyversion", "iam:attachuserpolicy",
    "iam:attachgrouppolicy", "iam:attachrolepolicy", "iam:putuserpolicy", "iam:putgrouppolicy",
    "iam:putrolepolicy", "iam:addusertogroup", "iam:createaccesskey", "iam:createloginprofile",
    "iam:updateloginprofile", "iam:updateassumerolepolicy", "iam:createservicespecificcredential",
    "iam:resetservicespecificcredential",
}

COMPUTE_CREATE = {
    "lambda:createfunction", "lambda:updatefunctioncode", "ec2:runinstances",
    "glue:createdevendpoint", "sagemaker:createnotebookinstance", "codebuild:createproject",
}

S3_OBJECT_ACTIONS = {
    "s3:getobject", "s3:putobject", "s3:deleteobject", "s3:getobjectacl", "s3:putobjectacl",
    "s3:getobjectversion", "s3:putobjectversionacl", "s3:getobjecttagging", "s3:putobjecttagging",
    "s3:deleteobjectversion", "s3:restoreobject", "s3:abortmultipartupload",
    "s3:listmultipartuploadparts",
}
S3_BUCKET_ACTIONS = {
    "s3:listbucket", "s3:listbucketversions", "s3:getbucketlocation", "s3:getbucketpolicy",
    "s3:putbucketpolicy", "s3:deletebucketpolicy", "s3:deletebucket", "s3:createbucket",
    "s3:getbucketacl", "s3:putbucketacl", "s3:getbucketversioning", "s3:putbucketversioning",
    "s3:getbuckettagging", "s3:putbuckettagging", "s3:getbucketnotification",
    "s3:putbucketnotification", "s3:getencryptionconfiguration",
}

SERVICE_PRINCIPAL_RE = re.compile(
    r"^[a-z0-9][a-z0-9.-]*\.(amazonaws\.com(\.cn)?|c2s\.ic\.gov|sc2s\.sgov\.gov)$"
)
CANONICAL_ID_RE = re.compile(r"^[0-9a-fA-F]{64}$")
SID_RE = re.compile(r"^[A-Za-z0-9]+$")
AWS_PRINCIPAL_ARN_PREFIXES = ("role/", "user/", "root", "mfa/", "role-with-path/", "user-with-path/")


def walk_duplicates(node, path: str = "") -> list[tuple[str, str, int]]:
    """트리 전체에서 두 번 나온 키 → (경로, 키, 줄)."""
    out: list[tuple[str, str, int]] = []
    if node.kind == "object":
        for key, line in node.duplicates:
            out.append((path, key, line))
        for key, _kl, child in node.pairs or []:
            out.extend(walk_duplicates(child, f"{path}.{key}" if path else key))
    elif node.kind == "array":
        for i, item in enumerate(node.items or []):
            out.extend(walk_duplicates(item, f"{path}[{i}]"))
    return out


def _first_letter_case_only(a: str, b: str) -> bool:
    """첫 글자만 대소문자가 다른 표기 (glue:getPartition ↔ glue:GetPartition) — AWS 정책에도 흔하다."""
    return len(a) == len(b) and a.lower() == b.lower() and a[1:] == b[1:]


class _Linter:
    def __init__(self, doc: PolicyDoc, db: ActionDB) -> None:
        self.doc = doc
        self.db = db
        self.out: list[Finding] = []
        self.sids: dict[str, int] = {}
        self._expanded_cache: dict[int, set[str]] = {}

    # -------------------------------------------------------------- 도우미
    def add(self, rule: str, detail: str = "", line: int | None = None,
            stmt: int | None = None, field: str = "") -> None:
        self.out.append(Finding(rule=rule, file=self.doc.name, detail=detail,
                                line=line, stmt=stmt, field=field))

    def _canon(self, action_lower: str) -> str:
        entry = self.db.entries.get(action_lower)
        return entry.name if entry else action_lower

    def _expanded(self, st: Statement) -> set[str]:
        if st.index not in self._expanded_cache:
            self._expanded_cache[st.index] = expand_actions_of(st, self.db)
        return self._expanded_cache[st.index]

    @staticmethod
    def _has_condition(st: Statement) -> bool:
        node = st.condition_node
        return bool(node and node.kind == "object" and node.pairs)

    @staticmethod
    def _condition_keys(st: Statement) -> set[str]:
        keys: set[str] = set()
        node = st.condition_node
        if node and node.kind == "object":
            for _op, _line, block in node.pairs or []:
                if block.kind == "object":
                    for key, _kl, _v in block.pairs or []:
                        keys.add(key.lower())
        return keys

    @staticmethod
    def _star_resource(st: Statement) -> bool:
        return st.resource_key == "Resource" and any(r.strip() == "*" for r in st.resource_values())

    @staticmethod
    def _is_allow(st: Statement) -> bool:
        return (st.effect or "").strip().lower() == "allow"

    def _effective_kind(self, st: Statement) -> str:
        if self.doc.kind == "mixed":
            return "resource" if st.principal_key else "identity"
        return self.doc.kind

    # -------------------------------------------------------------- 시작
    def run(self) -> list[Finding]:
        doc = self.doc
        if doc.parse_error is not None:
            err = doc.parse_error
            if err.kind == "empty":
                self.add("doc-empty", "문서가 비었다", 1)
            elif err.kind == "trailing":
                self.add("doc-trailing-content", err.message, err.line)
            else:
                self.add("doc-json-invalid", err.message, err.line)
            return self.out
        if doc.had_bom:
            self.add("doc-bom", "UTF-8 BOM — 첫 글자 앞에 보이지 않는 문자가 있다", 1)
        root = doc.root
        if root is None:
            self.add("doc-empty", "문서가 비었다", 1)
            return self.out
        if root.kind != "object":
            self.add("doc-root-not-object", f"최상위가 {root.kind} 다 — JSON 객체여야 한다", root.line)
            return self.out

        # 중복 키
        for path, key, line in walk_duplicates(root):
            where = f"{path}.{key}" if path else key
            self.add("doc-duplicate-key", f"키 {where!r} 가 두 번 나온다 — 뒤 값이 이긴다", line, field=where)

        # Version
        vhit = root.get("Version")
        if vhit is None:
            self.add("doc-version-missing", "Version 이 없다 — 2008-10-17 로 읽힌다", root.line, field="Version")
        elif vhit[2].kind != "string" or vhit[2].value not in ("2008-10-17", "2012-10-17"):
            self.add("doc-version-invalid",
                     f"Version {vhit[2].to_plain()!r} — 2012-10-17(또는 2008-10-17)이어야 한다",
                     vhit[1], field="Version")
        elif vhit[2].value == "2008-10-17":
            self.add("doc-version-legacy", "2008-10-17 — 정책 변수는 2012-10-17 부터다", vhit[1], field="Version")

        # 최상위 키
        for key, key_line, _v in root.pairs or []:
            if key not in ("Version", "Id", "Statement"):
                self.add("doc-unknown-top-key", f"'{key}'", key_line, field=key)
        idhit = root.get("Id")
        if idhit:
            if idhit[2].kind != "string" or not re.fullmatch(r"[A-Za-z0-9+=,.@_-]+", idhit[2].value):
                self.add("doc-id-invalid", f"Id {idhit[2].to_plain()!r}", idhit[1], field="Id")

        # 크기
        size = doc.size_chars
        limit = doc.limit
        label = CONTEXT_LABEL[doc.context_resolved]
        if size > limit:
            self.add("doc-size-over-limit",
                     f"{label} 상한 {limit:,}자(공백 제외) 중 {size:,}자 — {size - limit:,}자 넘는다",
                     root.line, field="크기")
        elif size > int(limit * 0.9):
            self.add("doc-size-near-limit",
                     f"{label} 상한 {limit:,}자 중 {size:,}자 ({size / limit * 100:.0f}%)",
                     root.line, field="크기")

        # Statement
        sh = root.get("Statement")
        if sh is None:
            self.add("doc-statement-missing", "Statement 가 없다", root.line, field="Statement")
            self._finish_doc_checks([])
            return self.out
        if sh[2].kind == "array" and not (sh[2].items or []):
            self.add("doc-statement-empty", "Statement 가 빈 배열이다", sh[1], field="Statement")
            self._finish_doc_checks([])
            return self.out
        if sh[2].kind not in ("array", "object"):
            self.add("stmt-not-object", f"Statement 가 {sh[2].kind} 다 — 객체 또는 객체 배열이어야 한다",
                     sh[1], field="Statement")
            self._finish_doc_checks([])
            return self.out
        if sh[2].kind == "object":
            self.add("doc-statement-not-array", "Statement 가 배열이 아니라 문장 하나다 (AWS 는 둘 다 받는다)",
                     sh[1], field="Statement")
        if doc.kind_detected == "mixed":
            self.add("doc-mixed-principal", "Principal 이 있는 문장과 없는 문장이 섞였다", root.line)

        for st in doc.statements:
            self._lint_stmt(st)
        self._finish_doc_checks(doc.statements)
        return self.out

    # -------------------------------------------------------------- 문서 수준 마무리
    def _finish_doc_checks(self, statements: list[Statement]) -> None:
        doc = self.doc
        if self.db.error:
            self.add("doc-action-db-missing", self.db.error, 1)
        if not statements:
            return
        allows = [s for s in statements if self._is_allow(s)]
        if not allows:
            self.add("doc-deny-only", "Deny 문장만 있다 — Allow 가 없으면 아무것도 허용하지 않는다", statements[0].line)
        # PassRole + 컴퓨트 생성
        if self.db.list:
            has_admin_star = any(
                s.action_key == "Action" and "*" in [a.strip() for a in s.action_values()]
                and (self._star_resource(s) or s.resource_key == "NotResource") for s in allows)
            allow_actions: set[str] = set()
            for s in allows:
                allow_actions |= self._expanded(s)
            if "iam:passrole" in allow_actions and not has_admin_star:
                chain = sorted(allow_actions & COMPUTE_CREATE)
                for action in chain[:3]:
                    self.add("risk-privesc-passrole-chain",
                             f"iam:PassRole + {self._canon(action)}",
                             None, None, "위험 조합")
            # Allow 와 Deny 가 같은 액션을 다룬다
            deny_actions: set[str] = set()
            for s in statements:
                if (s.effect or "").strip().lower() == "deny" and not self._has_condition(s):
                    deny_actions |= self._expanded(s)
            common = sorted(allow_actions & deny_actions)
            if common:
                shown = ", ".join(self._canon(a) for a in common[:3])
                more = f" 외 {len(common) - 3}개" if len(common) > 3 else ""
                self.add("risk-allow-deny-overlap",
                         f"{shown}{more} — 조건 없는 Deny 라 Allow 를 전부 덮는다",
                         None, None, "위험 조합")

    # -------------------------------------------------------------- 문장
    def _lint_stmt(self, st: Statement) -> None:
        node = st.node
        idx = st.index
        if node.kind != "object":
            self.add("stmt-not-object", f"Statement[{idx}] 이 {node.kind} 다", node.line, idx)
            return
        if not node.pairs:
            self.add("stmt-empty", "{}", node.line, idx)
            return
        for key, key_line, _v in node.pairs:
            if key not in STATEMENT_KEYS:
                self.add("stmt-unknown-key", f"'{key}' — 문장 키가 아니다", key_line, idx, key)

        # ---- Effect
        eff = node.get("Effect")
        if eff is None:
            self.add("stmt-effect-missing", "Effect 가 없다", node.line, idx, "Effect")
        elif eff[2].kind != "string":
            self.add("stmt-effect-invalid", f"Effect 가 {eff[2].kind} 다", eff[1], idx, "Effect")
        elif eff[2].value not in ("Allow", "Deny"):
            if eff[2].value.strip().lower() in ("allow", "deny"):
                canon = eff[2].value.strip().capitalize()
                self.add("stmt-effect-case", f"{eff[2].value!r} → {canon!r}", eff[1], idx, "Effect")
            else:
                self.add("stmt-effect-invalid", f"Effect {eff[2].value!r} — Allow 또는 Deny", eff[1], idx, "Effect")
        is_allow = self._is_allow(st)

        # ---- Sid
        sid = node.get("Sid")
        if sid is not None:
            if sid[2].kind != "string":
                self.add("stmt-sid-invalid-char", f"Sid 가 {sid[2].kind} 다", sid[1], idx, "Sid")
            else:
                value = sid[2].value
                if not SID_RE.fullmatch(value):
                    self.add("stmt-sid-invalid-char", f"Sid {value!r} — 영문·숫자만 쓸 수 있다",
                             sid[1], idx, "Sid")
                if value in self.sids:
                    self.add("stmt-sid-duplicate",
                             f"Sid {value!r} 가 문장 #{self.sids[value] + 1} 와 같다", sid[1], idx, "Sid")
                else:
                    self.sids[value] = idx

        # ---- Action / NotAction
        has_action = node.has("Action")
        has_notaction = node.has("NotAction")
        if has_action and has_notaction:
            self.add("stmt-action-and-notaction", "Action 과 NotAction 을 같이 썼다",
                     node.get("NotAction")[1], idx, "NotAction")
        if not has_action and not has_notaction:
            self.add("stmt-no-action", "Action 도 NotAction 도 없다", node.line, idx, "Action")
        if st.action_key:
            field = st.action_key
            if st.action_type_error == "type":
                self.add("stmt-action-type-invalid",
                         f"{field} 이 {st.action_node.kind} 다 — 문자열 또는 문자열 배열", st.action_node.line, idx, field)
            elif st.action_type_error == "item":
                self.add("stmt-action-item-type", f"{field} 배열 안에 문자열이 아닌 값이 있다",
                         st.action_node.line, idx, field)
            elif not st.actions or all(a.strip() == "" for a, _l in st.actions):
                self.add("stmt-action-empty", f"{field} 이 비었다", st.action_node.line, idx, field)
            else:
                self._lint_actions(st)

        # ---- Resource / NotResource
        has_res = node.has("Resource")
        has_notres = node.has("NotResource")
        if has_res and has_notres:
            self.add("stmt-resource-and-notresource", "Resource 와 NotResource 을 같이 썼다",
                     node.get("NotResource")[1], idx, "NotResource")
        kind = self._effective_kind(st)
        if st.resource_key:
            field = st.resource_key
            if st.resource_type_error == "type":
                self.add("stmt-resource-type-invalid",
                         f"{field} 이 {st.resource_node.kind} 다 — 문자열 또는 문자열 배열",
                         st.resource_node.line, idx, field)
            elif st.resource_type_error == "item":
                self.add("stmt-resource-type-invalid", f"{field} 배열 안에 문자열이 아닌 값이 있다",
                         st.resource_node.line, idx, field)
            elif not st.resources or all(r.strip() == "" for r, _l in st.resources):
                self.add("stmt-resource-empty", f"{field} 이 비었다", st.resource_node.line, idx, field)
            else:
                for raw, line in st.resources:
                    self._lint_resource(st, raw, line)
                self._lint_resource_duplicates(st)
        elif kind == "identity":
            self.add("stmt-resource-missing", "Resource·NotResource 둘 다 없다",
                     node.line, idx, "Resource")

        # ---- Principal
        if node.has("Principal") and node.has("NotPrincipal"):
            self.add("stmt-principal-and-notprincipal", "Principal 과 NotPrincipal 을 같이 썼다",
                     node.get("NotPrincipal")[1], idx, "NotPrincipal")
        if st.principal_key:
            field = st.principal_key
            if st.principal_type_error == "type":
                self.add("stmt-principal-type-invalid",
                         f"{field} 이 {st.principal_node.kind} 다 — \"*\" 또는 객체", st.principal_node.line, idx, field)
            elif st.principal_type_error == "value":
                self.add("prin-value-type-invalid", f"{field} 안의 값이 문자열·배열이 아니다",
                         st.principal_node.line, idx, field)
            elif not st.principals:
                self.add("prin-empty", f"{field} 이 비었다", st.principal_node.line, idx, field)
            else:
                self._lint_principals(st)
        elif kind in ("resource", "trust"):
            self.add("stmt-principal-missing", "리소스·신뢰 정책 문장에는 Principal 또는 NotPrincipal 이 있어야 한다",
                     node.line, idx, "Principal")
        if kind == "identity" and st.principal_key:
            self.add("stmt-principal-in-identity", "신원 정책에는 Principal·NotPrincipal 을 쓸 수 없다",
                     node.get(st.principal_key)[1], idx, st.principal_key)

        # ---- Condition
        if st.condition_node is not None:
            self._lint_condition(st)

        # ---- 신뢰 정책 몫
        if kind == "trust":
            self._lint_trust(st)

        # ---- 문장 위험 조합
        if is_allow:
            self._lint_stmt_risks(st)

    # -------------------------------------------------------------- 액션
    def _lint_actions(self, st: Statement) -> None:
        idx = st.index
        field = st.action_key or "Action"
        is_allow = self._is_allow(st)
        star_res = self._star_resource(st) or st.resource_key == "NotResource"
        has_cond = self._has_condition(st)
        seen: dict[str, int] = {}
        s3_obj: list[tuple[str, int, str]] = []
        s3_bucket: list[tuple[str, int, str]] = []
        for raw, line in st.actions:
            if raw.strip() == "":
                continue
            pat = parse_pattern(raw)
            if pat.has_whitespace:
                self.add("act-whitespace", f"{raw!r}", line, idx, field)
            if not pat.valid:
                if pat.error_kind == "chars":
                    self.add("act-invalid-char", pat.error, line, idx, field)
                else:
                    self.add("act-syntax-invalid", pat.error, line, idx, field)
                continue
            key = pat.text.lower()
            if key in seen:
                self.add("act-duplicate", f"{pat.text!r} 가 같은 문장에 또 있다 (line {seen[key]})",
                         line, idx, field)
            else:
                seen[key] = line
            if pat.is_all:
                if st.action_key == "NotAction":
                    self.add("act-notaction-star", "NotAction \"*\" — 아무 액션도 맞지 않는다", line, idx, field)
                elif is_allow:
                    total = f"{len(self.db.list):,}개" if self.db.list else "전체"
                    self.add("act-star", f"\"*\" — {total} 액션", line, idx, field)
                continue
            if not pat.service_case_ok:
                self.add("act-service-case", f"{pat.service} 접두사에 대문자 — {raw.strip()!r}",
                         line, idx, field)
            if not self.db.list:
                continue
            if not self.db.has_service(pat.service):
                sug = self.db.service_suggest(pat.service)
                tail = f" · 혹시 {', '.join(sug)}?" if sug else ""
                self.add("act-service-unknown", f"'{pat.service}'{tail}", line, idx, field)
                continue
            full = f"{pat.service}:{pat.action}"
            if pat.wildcard_kind == "":
                entry = self.db.lookup(full)
                if entry is None:
                    sug = self.db.suggest(pat.service, pat.action)
                    tail = f" · 혹시 {', '.join(sug)}?" if sug else " · 비슷한 액션 없음"
                    self.add("act-action-unknown", f"'{full}'{tail}", line, idx, field)
                elif entry.name != full and not _first_letter_case_only(pat.action, entry.action):
                    self.add("act-action-case", f"{full} → {entry.name}", line, idx, field)
            else:
                entries = self.db.expand(pat.service, pat.action)
                if not entries:
                    self.add("act-wildcard-no-match", f"{raw.strip()!r} 와 맞는 액션이 없다", line, idx, field)
                elif pat.wildcard_kind == "service":
                    if is_allow:
                        p_count = sum(1 for e in entries if "P" in e.levels)
                        self.add("act-service-wildcard",
                                 f"{pat.service}:* → {len(entries)}개 액션 · 권한 관리 {p_count}개",
                                 line, idx, field)
                        if pat.service in SENSITIVE_SERVICES and star_res and not has_cond:
                            self.add("act-sensitive-service-wildcard",
                                     f"{pat.service}:* + Resource \"*\" + 조건 없음 → {len(entries)}개 액션 "
                                     f"중 권한 관리 {p_count}개",
                                     line, idx, field)
                elif is_allow:
                    self.add("act-partial-wildcard", f"{raw.strip()!r} → {len(entries)}개 액션",
                             line, idx, field)
            # S3 객체·버킷 ARN 짝 — 문장마다 한 번만 적는다
            if pat.wildcard_kind == "" and pat.service == "s3":
                low = f"s3:{pat.action.lower()}"
                if low in S3_OBJECT_ACTIONS:
                    for res in st.resource_values():
                        text = res.strip()
                        if text.startswith("arn:") and parse_arn(text).ok and parse_arn(text).service == "s3":
                            resource_part = parse_arn(text).resource
                            if resource_part and "/" not in resource_part and "*" not in resource_part \
                                    and "${" not in text:
                                s3_obj.append((low, line, text))
                                break
                elif low in S3_BUCKET_ACTIONS:
                    for res in st.resource_values():
                        text = res.strip()
                        if text.startswith("arn:") and parse_arn(text).service == "s3" \
                                and (text.endswith("/*") or text.endswith("/${aws:username}/*")):
                            s3_bucket.append((low, line, text))
                            break
        if s3_obj:
            names = ", ".join(sorted({a for a, _l, _r in s3_obj}))
            self.add("act-s3-object-vs-bucket",
                     f"객체 액션 {names} 에 버킷 ARN — {s3_obj[0][2]} (객체 권한이 안 붙는다)",
                     s3_obj[0][1], idx, field)
        if s3_bucket:
            names = ", ".join(sorted({a for a, _l, _r in s3_bucket}))
            self.add("act-s3-object-vs-bucket",
                     f"버킷 액션 {names} 에 객체 ARN — {s3_bucket[0][2]}", s3_bucket[0][1], idx, field)

    # -------------------------------------------------------------- 리소스
    def _lint_resource(self, st: Statement, raw: str, line: int) -> None:
        idx = st.index
        field = st.resource_key or "Resource"
        is_allow = self._is_allow(st)
        if raw != raw.strip():
            self.add("res-whitespace", f"{raw!r}", line, idx, field)
        text = raw.strip()
        if text == "":
            return
        if text == "*":
            if is_allow:
                self.add("res-star-allow", "Resource \"*\"", line, idx, field)
            return
        if "${" in text:
            self._lint_variables(st, text, line)
        if not text.startswith("arn:"):
            self.add("res-syntax-invalid", f"{text!r} — \"*\" 도 arn: 도 아니다", line, idx, field)
            return
        known = self.db.services if self.db.services else None
        for rule, detail in analyze_arn(text, known):
            self.add(rule, detail, line, idx, field)

    def _lint_variables(self, st: Statement, text: str, line: int) -> None:
        idx = st.index
        field = st.resource_key or "Resource"
        from .arn import VARIABLE_RE, variables_in

        try:
            matched = VARIABLE_RE.findall(text)
        except re.error:  # pragma: no cover
            matched = []
        opens = text.count("${")
        closes = text.count("}")
        if opens > len(matched) or closes != len(matched):
            self.add("res-variable-malformed", f"${{...}} 짝이 맞지 않는다 — {text}", line, idx, field)
        for var in variables_in(text):
            name = var.strip()
            if not name or "{" in name or "}" in name or "$" in name or name == "*":
                self.add("res-variable-malformed", f"정책 변수 ${{{var}}} 표기가 깨졌다", line, idx, field)
                continue
            low = name.lower()
            from .conditions import POLICY_VARIABLE_FAMILIES, POLICY_VARIABLE_KEYS

            ok = low in POLICY_VARIABLE_KEYS or any(
                low.startswith(fam) and len(low) > len(fam) for fam in POLICY_VARIABLE_FAMILIES)
            if ok:
                continue
            if low.startswith("aws:"):
                self.add("res-variable-unknown", f"${{{name}}} — 모르는 aws: 정책 변수", line, idx, field)
            elif ":" in low:
                self.add("res-variable-service",
                         f"${{{name}}} — 서비스 고유 변수일 수 있다 (서비스 문서에서 확인)", line, idx, field)
            else:
                self.add("res-variable-unknown", f"${{{name}}} — 모르는 정책 변수", line, idx, field)
        if matched and self.doc.version == "2008-10-17":
            self.add("res-variable-legacy-version",
                     "Version 2008-10-17 에서는 ${...} 가 변수로 읽히지 않는다", line, idx, field)

    def _lint_resource_duplicates(self, st: Statement) -> None:
        idx = st.index
        field = st.resource_key or "Resource"
        entries = [(r, line) for r, line in st.resources if r.strip() != ""]
        norm = [re.sub(r"\$\{[^}]*\}", "X", r.strip()) for r, _line in entries]
        seen: set[str] = set()
        for (raw, line), key in zip(entries, norm):
            if key in seen:
                self.add("res-duplicate", f"{raw.strip()!r} 가 같은 문장에 또 있다", line, idx, field)
            seen.add(key)

    # -------------------------------------------------------------- 주체
    def _lint_principals(self, st: Statement) -> None:
        idx = st.index
        field = st.principal_key or "Principal"
        kind = self._effective_kind(st)
        is_allow = self._is_allow(st)
        has_cond = self._has_condition(st)
        if st.principal_key == "NotPrincipal" and is_allow:
            self.add("prin-notprincipal-allow",
                     "NotPrincipal + Allow — 빼려는 주체가 아니라 그 밖의 모두에게 연다",
                     st.principal_node.line, idx, field)
        star = any(pt in ("*", "AWS", "Service") and val.strip() == "*" for pt, val, _l in st.principals)
        if star and is_allow and st.principal_key == "Principal":
            if has_cond:
                self.add("prin-star-conditional",
                         "Principal \"*\" + 조건 있음",
                         st.principal_node.line, idx, field)
            else:
                self.add("prin-star-unconditional", "Principal \"*\" + 조건 없음",
                         st.principal_node.line, idx, field)
        for ptype, value, line in st.principals:
            self._lint_principal_entry(st, ptype, value, line, kind, is_allow, has_cond)

    def _lint_principal_entry(self, st: Statement, ptype: str, value: str, line: int,
                              kind: str, is_allow: bool, has_cond: bool) -> None:
        idx = st.index
        field = st.principal_key or "Principal"
        val = value.strip()
        if val == "":
            self.add("prin-empty", "Principal 값이 빈 문자열이다", line, idx, field)
            return
        if ptype == "*":
            if val != "*":
                self.add("prin-aws-invalid", f"문자열 Principal 은 \"*\" 만 쓸 수 있다 — {val!r}", line, idx, field)
            return
        if ptype.startswith("unknown:"):
            name = ptype.split(":", 1)[1]
            self.add("prin-type-unknown",
                     f"Principal 종류 {name!r} — AWS·Service·Federated·CanonicalUser 만",
                     line, idx, field)
            return
        if ptype == "AWS":
            if val == "*":
                return
            if re.fullmatch(r"[0-9]+", val):
                if len(val) != 12:
                    self.add("prin-account-invalid", f"계정 {val!r} 이 {len(val)}자리 — 12자리여야 한다",
                             line, idx, field)
                return
            if val.startswith("arn:"):
                if "*" in val or "?" in val:
                    self.add("prin-arn-wildcard", f"주체 ARN 에 와일드카드 — {val}", line, idx, field)
                    return
                parsed = parse_arn(val)
                if not parsed.ok:
                    self.add("prin-arn-invalid", f"{val} — {parsed.reason}", line, idx, field)
                    return
                if parsed.service != "iam":
                    self.add("prin-arn-invalid", f"AWS 주체 ARN 은 iam 서비스여야 한다 — {val}", line, idx, field)
                    return
                resource = parsed.resource
                if not (resource.startswith(("role/", "user/", "mfa/")) or resource == "root"):
                    self.add("prin-arn-invalid",
                             f"주체 ARN 리소스가 role/·user/·root 가 아니다 — {resource!r}", line, idx, field)
                    return
                if resource == "root":
                    if kind == "trust":
                        if has_cond:
                            self.add("prin-root-account-note", f"계정 root 위임 {val} (조건 있음)",
                                     line, idx, field)
                        # 조건 없으면 trust 쪽에서 trust-account-root-unconditional 로 적는다
                    else:
                        self.add("prin-root-account-note",
                                 f"계정 root 위임 {val} — 그 계정 전체가 쓸 수 있다", line, idx, field)
                return
            self.add("prin-aws-invalid",
                     f"AWS 주체 {val!r} — 12자리 계정·ARN·* 가 아니다", line, idx, field)
            return
        if ptype == "Service":
            if val == "*":
                self.add("prin-service-star", "Service 주체가 \"*\" 다 — 모든 AWS 서비스",
                         line, idx, field)
                return
            if not SERVICE_PRINCIPAL_RE.match(val.lower()):
                self.add("prin-service-not-aws-domain",
                         f"Service 주체 {val!r} — .amazonaws.com 도메인이 아니다", line, idx, field)
            return
        if ptype == "Federated":
            if val.startswith("arn:"):
                parsed = parse_arn(val)
                if not parsed.ok or parsed.service not in ("iam", "cognito-identity"):
                    self.add("prin-federated-invalid", f"Federated 주체 ARN {val}", line, idx, field)
            elif not re.fullmatch(r"[a-z0-9][a-z0-9.-]*\.[a-z]{2,}", val.lower()):
                self.add("prin-federated-invalid",
                         f"Federated 주체 {val!r} — IAM 공급자 ARN 또는 도메인이 아니다", line, idx, field)
            return
        if ptype == "CanonicalUser":
            if not CANONICAL_ID_RE.match(val):
                self.add("prin-canonical-id-format",
                         f"CanonicalUser {val[:20]}… — 64자리 16진수가 아니다", line, idx, field)
            return

    # -------------------------------------------------------------- 신뢰 정책
    def _lint_trust(self, st: Statement) -> None:
        idx = st.index
        field = st.principal_key or "Principal"
        is_allow = self._is_allow(st)
        if st.resource_key:
            self.add("stmt-resource-in-trust", "신뢰 정책에 Resource 가 있다 — 쓰지 않는다",
                     st.resource_node.line, idx, st.resource_key)
        if not is_allow:
            return
        cond_keys = self._condition_keys(st)
        has_cond = self._has_condition(st)
        has_source = "aws:sourceaccount" in cond_keys or "aws:sourcearn" in cond_keys
        actions_low = {a.strip().lower() for a in st.action_values()}
        expanded = self._expanded(st) if self.db.list else set()
        non_trust = sorted(a for a in (expanded or actions_low)
                           if a not in TRUST_ACTIONS and not a.startswith("sts:assumerolewith"))
        if non_trust:
            self.add("trust-action-not-sts",
                     f"신뢰 정책 액션 {', '.join(self._canon(a) for a in non_trust[:3])} — sts:AssumeRole 계열이 아니다",
                     st.node.line, idx, "Action")
        if "*" in actions_low or any(a in ("sts:*",) for a in actions_low):
            self.add("trust-action-star", "신뢰 정책 Action 이 \"*\" 또는 sts:*", st.node.line, idx, "Action")

        for ptype, value, line in st.principals:
            val = value.strip()
            if ptype == "Service" and val != "*":
                assume = "sts:assumerole" in (expanded or actions_low) or "sts:assumerole" in actions_low
                if assume and not has_source:
                    self.add("trust-service-confused-deputy",
                             f"Service 주체 {val} + sts:AssumeRole — aws:SourceAccount·aws:SourceArn 조건이 없다",
                             line, idx, field)
            elif ptype == "Federated":
                if not has_cond:
                    self.add("trust-federated-no-condition",
                             f"Federated 주체 {val} + 조건 없음 — 그 IdP 의 누구나 들어온다", line, idx, field)
                else:
                    aud = any(k.endswith(":aud") for k in cond_keys)
                    sub = any(k.endswith(":sub") for k in cond_keys)
                    if not aud:
                        self.add("trust-federated-no-aud",
                                 f"Federated 주체 {val} — :aud(대상) 조건이 없다", line, idx, field)
                    if not sub and "saml" not in val.lower():
                        self.add("trust-oidc-no-sub",
                                 f"Federated 주체 {val} — :sub(주체) 조건이 없다 — 테넌트 전체가 들어온다",
                                 line, idx, field)
            elif ptype == "AWS" and val.endswith(":root") and not has_cond:
                self.add("trust-account-root-unconditional",
                         f"계정 root 위임 {val} 에 조건이 없다 — 계정 전체에 열린다", line, idx, field)

    # -------------------------------------------------------------- 조건
    def _lint_condition(self, st: Statement) -> None:
        idx = st.index
        cnode = st.condition_node
        if cnode is None:
            return
        if cnode.kind != "object":
            self.add("cond-not-object", f"Condition 이 {cnode.kind} 다", cnode.line, idx, "Condition")
            return
        if not cnode.pairs:
            self.add("cond-empty", "Condition 이 빈 객체다", cnode.line, idx, "Condition")
            return
        for op_key, op_line, block in cnode.pairs:
            op = parse_operator(op_key)
            if not op.valid:
                self.add("cond-operator-unknown", f"{op_key!r} — {op.error}", op_line, idx, op_key)
                continue
            if not op.case_ok:
                self.add("cond-operator-case", f"{op_key} → {op.canonical}", op_line, idx, op_key)
            if block.kind != "object":
                self.add("cond-not-object", f"{op_key} 아래가 {block.kind} 다 — 조건 키 객체여야 한다",
                         block.line, idx, op_key)
                continue
            if not block.pairs:
                self.add("cond-empty", f"{op_key} 아래가 빈 객체다", block.line, idx, op_key)
                continue
            if op.set_op and len({k for k, _l, _v in block.pairs}) > 1:
                self.add("cond-foranyvalue-multi-key",
                         f"{op.canonical} 에 키 {len(block.pairs)}개를 묶었다", op_line, idx, op_key)
            for key, key_line, value_node in block.pairs:
                for rule, detail in check_key(key):
                    self.add(rule, detail, key_line, idx, key)
                for rule, detail in check_value(op, key, value_node.to_plain(), st.effect or ""):
                    self.add(rule, detail, key_line, idx, key)

    # -------------------------------------------------------------- 문장 위험
    def _lint_stmt_risks(self, st: Statement) -> None:
        idx = st.index
        if st.action_key is None:
            return
        actions_raw = st.action_values()
        actions_low = [a.strip().lower() for a in actions_raw]
        star_res = self._star_resource(st)
        not_res = st.resource_key == "NotResource"
        is_admin_star = st.action_key == "Action" and "*" in actions_low and (star_res or not_res)
        if is_admin_star:
            has_cond = self._has_condition(st)
            tail = " + 조건 있음" if has_cond else ""
            self.add("risk-admin-star", f"Action \"*\" + Resource \"*\"{tail}",
                     st.action_node.line if st.action_node else st.node.line, idx, "Action")
        if st.action_key == "NotAction" and "*" not in actions_low:
            field = "NotAction"
            if star_res or not_res:
                self.add("risk-notaction-allow-star",
                         f"뺀 액션: {', '.join(actions_low[:3])}",
                         st.action_node.line if st.action_node else st.node.line, idx, field)
            else:
                self.add("risk-notaction-allow",
                         f"뺀 액션: {', '.join(actions_low[:3])}",
                         st.action_node.line if st.action_node else st.node.line, idx, field)
        if not_res:
            self.add("risk-notresource-allow", "그 리소스 밖 전부",
                     st.resource_node.line if st.resource_node else st.node.line, idx, "NotResource")
        if not self.db.list or is_admin_star:
            return
        expanded = self._expanded(st)
        cond_keys = self._condition_keys(st)
        if star_res:
            if "iam:passrole" in expanded and "iam:passedtoservice" not in cond_keys:
                self.add("risk-passrole-unscoped",
                         "iam:PassedToService 조건 없음",
                         st.node.line, idx, "Action")
            if "sts:assumerole" in expanded:
                self.add("risk-sts-assumerole-star", "아무 역할이나 맡을 수 있다",
                         st.node.line, idx, "Action")
            escalation = sorted(expanded & IAM_ESCALATION)
            if escalation:
                names = ", ".join(self._canon(a) for a in escalation[:3])
                more = f" 외 {len(escalation) - 3}개" if len(escalation) > 3 else ""
                self.add("risk-privesc-iam-write",
                         f"{len(escalation)}개: {names}{more}",
                         st.node.line, idx, "Action")
            sensitive = sorted(expanded & SENSITIVE_READ)
            if sensitive:
                names = ", ".join(self._canon(a) for a in sensitive[:3])
                more = f" 외 {len(sensitive) - 3}개" if len(sensitive) > 3 else ""
                self.add("risk-sensitive-read-star",
                         f"{len(sensitive)}개: {names}{more}",
                         st.node.line, idx, "Action")
        # 와일드카드가 권한 관리 액션을 포함 + Resource "*"
        if st.action_key == "Action" and (star_res or not_res):
            for raw, line in st.actions:
                pat = parse_pattern(raw)
                if not pat.valid or pat.is_all or pat.wildcard_kind == "":
                    continue
                entries = self.db.expand(pat.service, pat.action)
                perm = [e for e in entries if "P" in e.levels]
                if perm:
                    names = ", ".join(e.name for e in perm[:3])
                    more = f" 외 {len(perm) - 3}개" if len(perm) > 3 else ""
                    self.add("risk-permission-management-wildcard",
                             f"{raw.strip()} → {len(entries)}개 중 권한 관리 {len(perm)}개 — {names}{more}",
                             line, idx, "Action")
                    break


def lint_policy(doc: PolicyDoc, db: ActionDB | None = None) -> list[Finding]:
    """정책 문서 하나를 읽고 걸린 규칙 목록을 돌려준다 (심각도 순)."""
    database = db if db is not None else get_db()
    findings = _Linter(doc, database).run()
    return sorted(findings, key=lambda f: f.sort_key())
