"""기준선(baseline) 대비 호환성 비교.

네 축을 본다: 이진 와이어 · 이름 기반 형식(ProtoJSON) · 소스/생성 API · 동작.
breaking(막음) / dangerous(rollout 의존) / compatible(호환) 로 나눈다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .finding import Finding, make_finding
from .model import (
    EMPTY, FIELD_MASK, INT_TYPES, OPERATION, ROLLOUT_PAIRS, SCALAR_SET, Model, Field, Enum,
    Message, Method, Service,
)
from .rule_defs import BLOCK, HOLD, NOTE, WARN

COMPATIBLE_RULES = {
    "diff-symbol-added", "diff-field-removed-reserved", "diff-field-required-removed",
    "diff-field-deprecated", "diff-field-added", "diff-enum-value-removed-reserved",
    "diff-method-added", "diff-method-deprecated",
}
HOLD_RULES = {"diff-baseline-missing", "diff-baseline-parse-error", "diff-current-parse-error"}


@dataclass
class DiffResult:
    findings: list[Finding] = field(default_factory=list)
    breaking: int = 0
    dangerous: int = 0
    compatible: int = 0
    hold: int = 0
    has_baseline: bool = False

    def summary_line(self) -> str:
        if not self.has_baseline:
            return "기준선 없음 — 호환성 비교 보류"
        return f"기준선 대비: breaking {self.breaking} · dangerous {self.dangerous} · compatible {self.compatible}"


def classify(finding: Finding) -> str:
    if finding.rule in HOLD_RULES or finding.severity == HOLD:
        return "hold"
    if finding.rule in COMPATIBLE_RULES or finding.severity == NOTE:
        return "compatible"
    if finding.severity == BLOCK:
        return "breaking"
    return "dangerous"


def _cat(fld: Field) -> str:
    if fld.is_map:
        return "map"
    if fld.resolved_kind == "scalar":
        return fld.resolved_type or fld.type_str
    if fld.resolved_kind == "enum":
        return "enum"
    if fld.resolved_kind == "message":
        return "message"
    return "unknown"


def _value_cat(kind: str | None, fq: str | None) -> str:
    if kind == "scalar":
        return fq or "scalar"
    if kind == "enum":
        return "enum"
    if kind == "message":
        return "message"
    return "unknown"


def _type_change(old_cat: str, old_fq: str | None, new_cat: str, new_fq: str | None) -> str | None:
    """None = 같음 · 'rollout' · 'breaking'."""
    if old_cat == new_cat:
        if old_cat in ("enum", "message") and old_fq != new_fq:
            return "breaking"
        return None
    if old_cat in SCALAR_SET and new_cat in SCALAR_SET:
        for group in ROLLOUT_PAIRS:
            if old_cat in group and new_cat in group:
                return "rollout"
        return "breaking"
    if {old_cat, new_cat} == {"message", "bytes"}:
        return "rollout"
    if (old_cat == "enum" and new_cat in INT_TYPES) or (new_cat == "enum" and old_cat in INT_TYPES):
        return "rollout"
    if old_cat == "message" and new_cat == "string":
        return "breaking"
    if old_cat == "map" or new_cat == "map":
        return "breaking"
    return "breaking"


def _field_type_change(old: Field, new: Field) -> str | None:
    if old.is_map and new.is_map:
        if old.map_key != new.map_key:
            return "breaking"
        old_cat = _value_cat(old.map_value_kind, old.map_value_type)
        new_cat = _value_cat(new.map_value_kind, new.map_value_type)
        return _type_change(old_cat, old.map_value_type, new_cat, new.map_value_type)
    if old.is_map != new.is_map:
        return "breaking"
    return _type_change(_cat(old), old.resolved_type, _cat(new), new.resolved_type)


class Differ:
    def __init__(self, baseline: Model, current: Model, has_baseline: bool,
                 baseline_errors: dict, current_errors: dict):
        self.base = baseline
        self.cur = current
        self.has_baseline = has_baseline
        self.base_errors = baseline_errors
        self.cur_errors = current_errors
        self.findings: list[Finding] = []

    def add(self, rule: str, message: str, *, file: str = "", line: int = 1,
            symbol: str = "") -> None:
        self.findings.append(make_finding(rule, message, file=file, line=line, symbol=symbol))

    # ------------------------------------------------------------------ 파일
    def compare_files(self) -> None:
        for path, binfo in self.base.files.items():
            if path in self.cur_errors:
                msg, line, col = self.cur_errors[path]
                self.add("diff-current-parse-error", f"{path}: {msg} — 이 파일의 비교를 건너뜁니다",
                         file=path, line=line)
                continue
            cinfo = self.cur.files.get(path)
            if cinfo is None:
                self.add("diff-file-removed", f"기준선 파일 '{path}' 이(가) 사라졌습니다",
                         file=path, line=1)
                continue
            if binfo.package != cinfo.package:
                self.add("diff-package-changed",
                         f"package '{binfo.package}' → '{cinfo.package}'",
                         file=path, line=cinfo.node.package_line or 1)
            if binfo.syntax != cinfo.syntax:
                self.add("diff-syntax-changed", f"syntax {binfo.syntax} → {cinfo.syntax}",
                         file=path, line=cinfo.node.syntax_line or 1)

    # ------------------------------------------------------------------ 메시지
    def compare_messages(self) -> None:
        for fq, bmsg in self.base.messages.items():
            if bmsg.file_path in self.cur_errors:
                continue
            cmsg = self.cur.messages.get(fq)
            if cmsg is None:
                self.add("diff-message-removed", f"메시지 {fq} 삭제",
                         file=bmsg.file_path, line=bmsg.line, symbol=fq)
                continue
            self.compare_message(bmsg, cmsg)
        for fq, cmsg in self.cur.messages.items():
            if fq not in self.base.messages and cmsg.file_path not in self.base_errors:
                self.add("diff-symbol-added", f"새 메시지 {fq}", file=cmsg.file_path,
                         line=cmsg.line, symbol=fq)

    def compare_message(self, old: Message, new: Message) -> None:
        old_by_name = {f.name: f for f in old.fields}
        old_by_number = {f.number: f for f in old.fields}
        new_by_name = {f.name: f for f in new.fields}
        new_by_number = {f.number: f for f in new.fields}
        old_oneofs = set(old.oneof_names())

        for of in old.fields:
            symbol = f"{new.fq_name}.{of.name}"
            nf = new_by_name.get(of.name)
            if nf is not None:
                if nf.number != of.number:
                    self.add("diff-field-number-changed",
                             f"{of.name}: 번호 {of.number} → {nf.number}",
                             file=new.file_path, line=nf.line, symbol=symbol)
                    continue
                self._compare_same_field(new, old, of, nf)
                continue
            # 이름이 사라짐 — 번호가 같은 새 필드가 있는지
            by_num = new_by_number.get(of.number)
            if by_num is not None and by_num.name != of.name:
                change = _field_type_change(of, by_num)
                if change is not None:
                    self.add("diff-field-number-reused",
                             f"번호 {of.number}: '{of.name}'({_cat(of)}) 삭제 후 '{by_num.name}'({_cat(by_num)}) 가 재사용",
                             file=new.file_path, line=by_num.line, symbol=symbol)
                else:
                    self.add("diff-field-renamed",
                             f"번호 {of.number} 이름 변경: '{of.name}' → '{by_num.name}' (JSON·소스 이름 계약)",
                             file=new.file_path, line=by_num.line, symbol=symbol)
                continue
            if of.oneof:
                self.add("diff-oneof-member-removed",
                         f"oneof '{of.oneof}' 멤버 '{of.name}' 삭제",
                         file=new.file_path, line=new.line, symbol=symbol)
                continue
            if new.reserved_contains(of.number):
                if of.name in new.reserved_names:
                    self.add("diff-field-removed-reserved",
                             f"필드 '{of.name}'(번호 {of.number}) 삭제 + 번호·이름 reserved",
                             file=new.file_path, line=new.line, symbol=symbol)
                else:
                    self.add("diff-field-removed-name-not-reserved",
                             f"필드 '{of.name}'(번호 {of.number}) 삭제 — 번호는 reserved, 이름 '{of.name}' 은 아님",
                             file=new.file_path, line=new.line, symbol=symbol)
            else:
                self.add("diff-field-removed-unreserved",
                         f"필드 '{of.name}'(번호 {of.number}) 가 reserved 없이 삭제됨",
                         file=new.file_path, line=new.line, symbol=symbol)

        for nf in new.fields:
            if nf.name in old_by_name or nf.number in old_by_number:
                continue
            symbol = f"{new.fq_name}.{nf.name}"
            if old.reserved_contains(nf.number):
                self.add("diff-reserved-number-reused",
                         f"기준선에서 reserved 였던 번호 {nf.number} 를 새 필드 '{nf.name}' 이 사용",
                         file=new.file_path, line=nf.line, symbol=symbol)
            elif nf.label == "required":
                self.add("diff-field-added-required", f"새 필드 '{nf.name}'(번호 {nf.number}) 가 required 입니다",
                         file=new.file_path, line=nf.line, symbol=symbol)
            elif nf.oneof and nf.oneof in old_oneofs:
                self.add("diff-oneof-member-added",
                         f"기존 oneof '{nf.oneof}' 에 새 멤버 '{nf.name}' 추가",
                         file=new.file_path, line=nf.line, symbol=symbol)
            else:
                self.add("diff-field-added", f"새 필드 '{nf.name}'(번호 {nf.number})",
                         file=new.file_path, line=nf.line, symbol=symbol)

    def _compare_same_field(self, new_msg: Message, old_msg: Message, of: Field, nf: Field) -> None:
        symbol = f"{new_msg.fq_name}.{nf.name}"
        # 타입
        change = _field_type_change(of, nf)
        if change == "breaking":
            self.add("diff-field-type-breaking",
                     f"{of.name}: 타입 {of.type_str} → {nf.type_str} (와이어 표현이 다름)",
                     file=new_msg.file_path, line=nf.line, symbol=symbol)
        elif change == "rollout":
            self.add("diff-field-type-rollout",
                     f"{of.name}: 타입 {of.type_str} → {nf.type_str} (와이어는 같지만 값 범위·의미가 달라 rollout 필요)",
                     file=new_msg.file_path, line=nf.line, symbol=symbol)
        # cardinality / required / presence
        if of.label != nf.label:
            if of.label == "required" and nf.label != "required":
                self.add("diff-field-required-removed", f"{of.name}: required → {nf.label}",
                         file=new_msg.file_path, line=nf.line, symbol=symbol)
            elif of.label != "required" and nf.label == "required":
                self.add("diff-field-required-added", f"{of.name}: {of.label} → required",
                         file=new_msg.file_path, line=nf.line, symbol=symbol)
            elif {of.label, nf.label} == {"singular", "optional"}:
                self.add("diff-presence-changed",
                         f"{of.name}: {of.label} → {nf.label} (presence 의미·생성 API 변경)",
                         file=new_msg.file_path, line=nf.line, symbol=symbol)
            else:
                self.add("diff-field-cardinality-changed",
                         f"{of.name}: {of.label} → {nf.label}",
                         file=new_msg.file_path, line=nf.line, symbol=symbol)
        # oneof
        if of.oneof != nf.oneof:
            if of.oneof is None and nf.oneof is not None:
                if nf.oneof in old_msg.oneof_names():
                    self.add("diff-field-oneof-moved",
                             f"{of.name}: 기존 oneof '{nf.oneof}' 로 이동",
                             file=new_msg.file_path, line=nf.line, symbol=symbol)
                else:
                    self.add("diff-field-oneof-new",
                             f"{of.name}: 새 oneof '{nf.oneof}' 로 이동 (explicit presence → oneof)",
                             file=new_msg.file_path, line=nf.line, symbol=symbol)
            elif of.oneof is not None and nf.oneof is None:
                self.add("diff-field-oneof-moved", f"{of.name}: oneof '{of.oneof}' 밖으로 이동",
                         file=new_msg.file_path, line=nf.line, symbol=symbol)
            else:
                self.add("diff-field-oneof-moved",
                         f"{of.name}: oneof '{of.oneof}' → '{nf.oneof}'",
                         file=new_msg.file_path, line=nf.line, symbol=symbol)
        # JSON 이름
        if of.json_name != nf.json_name:
            self.add("diff-field-json-name-changed",
                     f"{of.name}: JSON 이름 '{of.json_name}' → '{nf.json_name}'",
                     file=new_msg.file_path, line=nf.line, symbol=symbol)
        # proto2 default
        od, nd = of.default_option(), nf.default_option()
        if od != nd and (od is not None or nd is not None):
            self.add("diff-field-default-changed", f"{of.name}: default {od!r} → {nd!r}",
                     file=new_msg.file_path, line=nf.line, symbol=symbol)
        # deprecated
        if not of.deprecated() and nf.deprecated():
            self.add("diff-field-deprecated", f"{of.name}: deprecated = true 추가",
                     file=new_msg.file_path, line=nf.line, symbol=symbol)

    # ------------------------------------------------------------------ enum
    def compare_enums(self) -> None:
        for fq, ben in self.base.enums.items():
            if ben.file_path in self.cur_errors:
                continue
            cen = self.cur.enums.get(fq)
            if cen is None:
                self.add("diff-enum-removed", f"enum {fq} 삭제", file=ben.file_path,
                         line=ben.line, symbol=fq)
                continue
            self.compare_enum(ben, cen)
        for fq, cen in self.cur.enums.items():
            if fq not in self.base.enums and cen.file_path not in self.base_errors:
                self.add("diff-symbol-added", f"새 enum {fq}", file=cen.file_path,
                         line=cen.line, symbol=fq)

    def compare_enum(self, old: Enum, new: Enum) -> None:
        old_by_name = {v.name: v for v in old.values}
        old_by_number = {v.number: v for v in old.values}
        new_by_name = {v.name: v for v in new.values}
        new_by_number = {v.number: v for v in new.values}
        symbol_base = new.fq_name

        # 0 값
        old_zero = old_by_number.get(0)
        new_zero = new_by_number.get(0)
        zero_changed_names: set[str] = set()
        if old_zero is not None:
            if new_zero is None or new_zero.name != old_zero.name:
                self.add("diff-enum-zero-changed",
                         f"0 값: '{old_zero.name}' → {('없음' if new_zero is None else repr(new_zero.name))}",
                         file=new.file_path, line=new_zero.line if new_zero else new.line,
                         symbol=symbol_base)
                zero_changed_names.add(old_zero.name)

        for ov in old.values:
            ov_symbol = f"{symbol_base}.{ov.name}"
            nv = new_by_name.get(ov.name)
            if nv is not None:
                if nv.number != ov.number:
                    self.add("diff-enum-number-changed",
                             f"{ov.name}: 번호 {ov.number} → {nv.number}",
                             file=new.file_path, line=nv.line, symbol=ov_symbol)
                if not ov.deprecated() and nv.deprecated():
                    self.add("diff-field-deprecated", f"enum 값 {ov.name}: deprecated = true 추가",
                             file=new.file_path, line=nv.line, symbol=ov_symbol)
                continue
            if ov.name in zero_changed_names:
                continue
            same_number = new_by_number.get(ov.number)
            if same_number is not None and same_number.name != ov.name:
                self.add("diff-enum-value-renamed",
                         f"번호 {ov.number} enum 값 이름 '{ov.name}' → '{same_number.name}'",
                         file=new.file_path, line=same_number.line, symbol=ov_symbol)
            elif new.reserved_contains(ov.number):
                if ov.name in new.reserved_names:
                    self.add("diff-enum-value-removed-reserved",
                             f"enum 값 '{ov.name}'(번호 {ov.number}) 삭제 + 번호·이름 reserved",
                             file=new.file_path, line=new.line, symbol=ov_symbol)
                else:
                    self.add("diff-enum-value-removed-reserved",
                             f"enum 값 '{ov.name}'(번호 {ov.number}) 삭제 + 번호 reserved",
                             file=new.file_path, line=new.line, symbol=ov_symbol)
            else:
                self.add("diff-enum-value-removed-unreserved",
                         f"enum 값 '{ov.name}'(번호 {ov.number}) 가 reserved 없이 삭제됨",
                         file=new.file_path, line=new.line, symbol=ov_symbol)

        for nv in new.values:
            if nv.name in old_by_name or nv.number in old_by_number:
                continue
            nv_symbol = f"{symbol_base}.{nv.name}"
            if old.reserved_contains(nv.number):
                self.add("diff-enum-value-number-reused",
                         f"기준선에서 reserved 였던 enum 번호 {nv.number} 를 새 값 '{nv.name}' 이 사용",
                         file=new.file_path, line=nv.line, symbol=nv_symbol)
            else:
                self.add("diff-enum-value-added", f"enum 값 '{nv.name}'(번호 {nv.number}) 추가",
                         file=new.file_path, line=nv.line, symbol=nv_symbol)

    # ------------------------------------------------------------------ 서비스
    def compare_services(self) -> None:
        current_by_short: dict[str, list[Service]] = {}
        for fq, svc in self.cur.services.items():
            current_by_short.setdefault(svc.name, []).append(svc)
        for fq, bsvc in self.base.services.items():
            if bsvc.file_path in self.cur_errors:
                continue
            csvc = self.cur.services.get(fq)
            if csvc is None:
                moved = [s for s in current_by_short.get(bsvc.name, []) if s.fq_name != fq]
                if moved:
                    self.add("diff-service-moved-package",
                             f"서비스 {fq} → {moved[0].fq_name} (gRPC 메서드 경로 변경)",
                             file=moved[0].file_path, line=moved[0].line, symbol=fq)
                else:
                    self.add("diff-service-removed", f"서비스 {fq} 삭제",
                             file=bsvc.file_path, line=bsvc.line, symbol=fq)
                continue
            self.compare_service(bsvc, csvc)
        for fq, csvc in self.cur.services.items():
            if fq not in self.base.services and csvc.file_path not in self.base_errors:
                self.add("diff-symbol-added", f"새 서비스 {fq}", file=csvc.file_path,
                         line=csvc.line, symbol=fq)

    def compare_service(self, old: Service, new: Service) -> None:
        old_methods = {m.name: m for m in old.methods}
        new_methods = {m.name: m for m in new.methods}
        for name, om in old_methods.items():
            symbol = f"{new.fq_name}.{name}"
            nm = new_methods.get(name)
            if nm is None:
                self.add("diff-method-removed", f"RPC {name} 삭제", file=new.file_path,
                         line=new.line, symbol=symbol)
                continue
            oi = om.input_fq or om.input_type_str
            ni = nm.input_fq or nm.input_type_str
            oo = om.output_fq or om.output_type_str
            no = nm.output_fq or nm.output_type_str
            if oi != ni:
                self.add("diff-method-input-changed", f"{name}: 입력 {oi} → {ni}",
                         file=new.file_path, line=nm.line, symbol=symbol)
            if oo != no:
                self.add("diff-method-output-changed", f"{name}: 출력 {oo} → {no}",
                         file=new.file_path, line=nm.line, symbol=symbol)
            if (om.client_streaming, om.server_streaming) != (nm.client_streaming, nm.server_streaming):
                self.add("diff-method-streaming-changed",
                         f"{name}: 스트리밍 {_stream_label(om)} → {_stream_label(nm)}",
                         file=new.file_path, line=nm.line, symbol=symbol)
            if not om.deprecated() and nm.deprecated():
                self.add("diff-method-deprecated", f"RPC {name}: deprecated = true 추가",
                         file=new.file_path, line=nm.line, symbol=symbol)
        for name, nm in new_methods.items():
            if name not in old_methods:
                self.add("diff-method-added", f"새 RPC {name}", file=new.file_path,
                         line=nm.line, symbol=f"{new.fq_name}.{name}")

    # ------------------------------------------------------------------ 실행
    def run(self) -> DiffResult:
        result = DiffResult(has_baseline=self.has_baseline)
        if not self.has_baseline:
            result.findings.append(make_finding(
                "diff-baseline-missing", "기준선(baseline/)이 없어 호환성 비교를 하지 않고 보류합니다",
                file="", line=1))
            result.hold = 1
            return result
        for path, (msg, line, col) in sorted(self.base_errors.items()):
            # 구문 오류가 있는 기준선 파일은 건너뛰고 hold 로 남긴다 (나머지 파일은 계속 비교)
            self.findings.append(make_finding(
                "diff-baseline-parse-error", f"{path}: {msg} — 이 기준선 파일은 비교를 건너뜁니다",
                file="baseline/" + path, line=line))
        self.compare_files()
        self.compare_messages()
        self.compare_enums()
        self.compare_services()
        self.findings.sort(key=lambda f: f.sort_key())
        for f in self.findings:
            kind = classify(f)
            if kind == "breaking":
                result.breaking += 1
            elif kind == "dangerous":
                result.dangerous += 1
            elif kind == "compatible":
                result.compatible += 1
            else:
                result.hold += 1
        result.findings = self.findings
        return result


def _stream_label(m: Method) -> str:
    if m.client_streaming and m.server_streaming:
        return "bidi"
    if m.client_streaming:
        return "client-stream"
    if m.server_streaming:
        return "server-stream"
    return "unary"


def diff_models(baseline: Model, current: Model, *, has_baseline: bool,
                baseline_errors: dict | None = None, current_errors: dict | None = None) -> DiffResult:
    return Differ(baseline, current, has_baseline, baseline_errors or {}, current_errors or {}).run()


def diff_bundle(bundle) -> DiffResult:
    return diff_models(bundle.baseline_model, bundle.model, has_baseline=bundle.has_baseline,
                       baseline_errors=bundle.baseline_errors, current_errors=bundle.errors)
