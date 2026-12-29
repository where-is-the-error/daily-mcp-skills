#!/usr/bin/env python3
"""독립 구현 대조 — 우리 파서·모델을 protoc(grpc_tools)의 FileDescriptorProto 와 맞대고,
와이어 타입 변화 분류를 google.protobuf 동적 메시지로 실제 왕복해 확인한다.

    python3 tools/crosscheck.py --corpus /workspace/.tmp-day43/corpus --out work/crosscheck.json

개발용 의존성: grpcio-tools (protoc 35.1 · libprotoc). 저장소 런타임 의존성은 mcp 뿐이다.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = Path(__file__).resolve().parent
for p in (ROOT, TOOLS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from corpus_probe import collect  # noqa: E402
from proto_guard.bundle import Bundle, build  # noqa: E402
from proto_guard.diff import _type_change  # noqa: E402
from proto_guard.errors import ParseError  # noqa: E402
from proto_guard.parser import parse  # noqa: E402

DEFAULT_PYDEPS = os.environ.get("GRPC_TOOLS_PYDEPS", "/workspace/.tmp-day43/pydeps")

TYPE_NAMES = {
    1: "double", 2: "float", 3: "int64", 4: "uint64", 5: "int32", 6: "fixed64",
    7: "fixed32", 8: "bool", 9: "string", 10: "group", 11: "message", 12: "bytes",
    13: "uint32", 14: "enum", 15: "sfixed32", 16: "sfixed64", 17: "sint32", 18: "sint64",
}
LABELS = {1: "optional", 2: "required", 3: "repeated"}


def classify_pair(old_cat: str, new_cat: str) -> str:
    return _type_change(old_cat, None, new_cat, None) or "same"


def model_counts(model) -> dict:
    msgs = list(model.messages.values())
    enums = list(model.enums.values())
    svcs = list(model.services.values())
    return {"files": len(model.files), "messages": len(msgs),
            "fields": sum(len(m.fields) for m in msgs),
            "enums": len(enums), "enum_values": sum(len(e.values) for e in enums),
            "services": len(svcs), "methods": sum(len(s.methods) for s in svcs)}


# ---------------------------------------------------------------------- 우리 스냅샷


def _our_field_cat(fld) -> str:
    if fld.is_map:
        return "map"
    if fld.resolved_kind == "group":
        return "group"
    if fld.resolved_kind == "scalar":
        return fld.resolved_type
    if fld.resolved_kind == "enum":
        return "enum"
    if fld.resolved_kind == "message":
        return "message"
    return "unknown"


def our_snapshot(info) -> dict:
    messages: dict[str, dict[int, tuple]] = {}
    enums: dict[str, list[tuple[str, int]]] = {}
    services: dict[str, dict[str, tuple]] = {}
    for msg in info.messages:
        _walk_our_msg(msg, messages, enums)
    for en in info.enums:
        enums[en.fq_name] = [(v.name, v.number) for v in en.values]
    for svc in info.services:
        services[svc.fq_name] = {
            m.name: ((m.input_fq or m.input_type_str).lstrip("."),
                     (m.output_fq or m.output_type_str).lstrip("."),
                     m.client_streaming, m.server_streaming)
            for m in svc.methods
        }
    return {"messages": messages, "enums": enums, "services": services}


def _walk_our_msg(msg, messages, enums) -> None:
    fields = {}
    for fld in msg.fields:
        if fld.resolved_kind == "group":
            continue  # protoc descriptor 에서 group 은 nested group 메시지와 필드로 복잡하게 나온다
        label = fld.label
        if fld.is_map:
            label = "repeated"
        elif label in ("singular", "optional"):
            label = "optional"
        oneof = None if fld.explicit_optional else fld.oneof
        fields[fld.number] = (fld.name, _our_field_cat(fld), label, oneof,
                              bool(fld.explicit_optional), fld.json_name)
    messages[msg.fq_name] = fields
    for sub in msg.nested_messages:
        _walk_our_msg(sub, messages, enums)
    for en in msg.nested_enums:
        enums[en.fq_name] = [(v.name, v.number) for v in en.values]


# ---------------------------------------------------------------------- protoc 스냅샷


def fd_snapshot(fd) -> dict:
    from google.protobuf import descriptor_pb2  # noqa: F401
    messages: dict[str, dict[int, tuple]] = {}
    enums: dict[str, list[tuple[str, int]]] = {}
    services: dict[str, dict[str, tuple]] = {}
    pkg = fd.package

    def full(prefix: str, name: str) -> str:
        return f"{prefix}.{name}" if prefix else name

    def walk_enum(e, prefix):
        fq = full(prefix, e.name)
        enums[fq] = [(v.name, v.number) for v in e.value]

    def walk_msg(m, prefix):
        fq = full(prefix, m.name)
        if m.options.map_entry:
            return
        nested_entries = {full(fq, n.name) for n in m.nested_type if n.options.map_entry}
        fields = {}
        for f in m.field:
            if f.type == 10:  # group
                continue
            cat = TYPE_NAMES.get(f.type, "unknown")
            if cat == "message":
                cat = "map" if f.type_name.lstrip(".") in nested_entries else "message"
            label = LABELS.get(f.label, "optional")
            oneof = None
            if f.HasField("oneof_index") and not f.proto3_optional:
                oneof = m.oneof_decl[f.oneof_index].name
            fields[f.number] = (f.name, cat, label, oneof, bool(f.proto3_optional), f.json_name)
        messages[fq] = fields
        for n in m.nested_type:
            walk_msg(n, fq)
        for e in m.enum_type:
            walk_enum(e, fq)

    for m in fd.message_type:
        walk_msg(m, pkg)
    for e in fd.enum_type:
        walk_enum(e, pkg)
    for s in fd.service:
        services[full(pkg, s.name)] = {
            meth.name: (meth.input_type.lstrip("."), meth.output_type.lstrip("."),
                        bool(meth.client_streaming), bool(meth.server_streaming))
            for meth in s.method
        }
    return {"messages": messages, "enums": enums, "services": services}


def snapshot_counts(snap: dict) -> dict:
    return {
        "messages": len(snap["messages"]),
        "fields": sum(len(v) for v in snap["messages"].values()),
        "enums": len(snap["enums"]),
        "enum_values": sum(len(v) for v in snap["enums"].values()),
        "services": len(snap["services"]),
        "methods": sum(len(v) for v in snap["services"].values()),
    }


# ---------------------------------------------------------------------- protoc 실행


def _protoc_env(pydeps: Path) -> dict:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(pydeps) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return env


def protoc_batch(keys: list[str], includes: list[str], out_pb: Path, pydeps: Path) -> subprocess.CompletedProcess:
    cmd = [sys.executable, "-m", "grpc_tools.protoc"]
    cmd += [f"-I{inc}" for inc in includes]
    cmd += [f"--descriptor_set_out={out_pb}", *keys]
    return subprocess.run(cmd, cwd=includes[0], env=_protoc_env(pydeps),
                          capture_output=True, text=True, timeout=180)


def compile_group(group_items: list[dict], pydeps: Path, tmp: Path, batch_size: int = 40) -> tuple[dict[str, dict], list[dict]]:
    """파일 키 → protoc 스냅샷 · 실패 목록."""
    from google.protobuf import descriptor_pb2
    includes = group_items[0]["includes"]
    keys = [it["key"] for it in group_items]
    snaps: dict[str, dict] = {}
    failures: list[dict] = []

    def run_batch(batch: list[str], tag: str) -> bool:
        out_pb = tmp / f"desc-{tag}.pb"
        proc = protoc_batch(batch, includes, out_pb, pydeps)
        if proc.returncode != 0 or not out_pb.exists():
            return False
        fds = descriptor_pb2.FileDescriptorSet()
        fds.ParseFromString(out_pb.read_bytes())
        wanted = set(batch)
        for fd in fds.file:
            if fd.name in wanted:
                snaps[fd.name] = fd_snapshot(fd)
        return True

    for start in range(0, len(keys), batch_size):
        chunk = keys[start:start + batch_size]
        if run_batch(chunk, f"b{start}"):
            continue
        for key in chunk:
            ok = run_batch([key], f"s{abs(hash(key)) % 10_000_000}")
            if not ok:
                failures.append({"file": key})
    # 배치가 성공했지만 descriptor 에 안 들어온 파일이 있으면 실패로
    for key in keys:
        if key not in snaps and not any(f["file"] == key for f in failures):
            failures.append({"file": key})
    return snaps, failures


# ---------------------------------------------------------------------- 비교


def compare_file(key: str, ours: dict, theirs: dict) -> dict:
    out = {"counts_match": True, "mismatches": [], "fields_compared": 0, "fields_match": 0}
    oc, tc = snapshot_counts(ours), snapshot_counts(theirs)
    if oc != tc:
        out["counts_match"] = False
        out["mismatches"].append({"file": key, "kind": "counts", "ours": oc, "protoc": tc})
    for fq, tfields in theirs["messages"].items():
        ofields = ours["messages"].get(fq)
        if ofields is None:
            out["mismatches"].append({"file": key, "kind": "message-missing", "symbol": fq})
            continue
        if set(ofields) != set(tfields):
            out["mismatches"].append({"file": key, "kind": "field-numbers", "symbol": fq,
                                      "ours": sorted(ofields), "protoc": sorted(tfields)})
        for num, tval in tfields.items():
            oval = ofields.get(num)
            if oval is None:
                continue
            out["fields_compared"] += 1
            # json_name 은 proto2 에서도 descriptor 가 채운다 — 그대로 비교
            if oval == tval:
                out["fields_match"] += 1
            else:
                out["mismatches"].append({"file": key, "kind": "field", "symbol": fq, "number": num,
                                          "ours": list(oval), "protoc": list(tval)})
    for fq, tvals in theirs["enums"].items():
        ovals = ours["enums"].get(fq)
        if ovals != tvals:
            out["mismatches"].append({"file": key, "kind": "enum", "symbol": fq,
                                      "ours": ovals, "protoc": tvals})
    for fq, tvals in theirs["services"].items():
        ovals = ours["services"].get(fq)
        if ovals != tvals:
            out["mismatches"].append({"file": key, "kind": "service", "symbol": fq,
                                      "ours": ovals, "protoc": tvals})
    return out


# ---------------------------------------------------------------------- 깨진 파일 · 와이어 행렬


SYNTAX_BROKEN = {
    "broken_syntax.proto": 'syntax = "proto3";\npackage t.v1;\nmessage M { string a = ; }\n',
    "broken_unclosed.proto": 'syntax = "proto3";\npackage t.v1;\nmessage M {\n  string a = 1;\n',
}

SEMANTIC_BROKEN = {
    "dup_number.proto": 'syntax = "proto3";\npackage t.v1;\nmessage M {\n  string a = 1;\n  string b = 1;\n}\n',
    "unknown_type.proto": 'syntax = "proto3";\npackage t.v1;\nmessage M {\n  Missing a = 1;\n}\n',
    "bad_map_key.proto": 'syntax = "proto3";\npackage t.v1;\nmessage M {\n  map<M, string> a = 1;\n}\n',
}


def broken_fixtures(pydeps: Path, tmp: Path) -> dict:
    d = tmp / "broken"
    d.mkdir(parents=True, exist_ok=True)
    result = {"syntax": [], "semantic": []}
    for name, text in SYNTAX_BROKEN.items():
        (d / name).write_text(text)
        our_err = False
        try:
            parse(text, name)
        except ParseError:
            our_err = True
        proc = protoc_batch([name], [str(d)], tmp / f"{name}.pb", pydeps)
        result["syntax"].append({"file": name, "our_parse_error": our_err,
                                 "protoc_rejected": proc.returncode != 0,
                                 "agree": our_err and proc.returncode != 0})
    from proto_guard.bundle import Bundle, add_source
    from proto_guard.lint import lint_bundle
    for name, text in SEMANTIC_BROKEN.items():
        (d / name).write_text(text)
        proc = protoc_batch([name], [str(d)], tmp / f"{name}.pb", pydeps)
        b = Bundle()
        add_source(b, name, text)
        blocked = any(f.severity == "block" for f in lint_bundle(b))
        result["semantic"].append({"file": name, "our_block": blocked,
                                   "protoc_rejected": proc.returncode != 0,
                                   "agree": blocked and proc.returncode != 0})
    return result


def _make_fd(pkg: str, msg: str, ftype: int, type_name: str | None = None):
    from google.protobuf import descriptor_pb2
    fd = descriptor_pb2.FileDescriptorProto(name=f"{pkg.replace('.', '_')}.proto", package=pkg, syntax="proto3")
    m = fd.message_type.add()
    m.name = msg
    f = m.field.add()
    f.name = "a"
    f.number = 1
    f.label = 1  # optional
    f.type = ftype
    f.json_name = "a"
    if type_name:
        f.type_name = type_name
    return fd


TYPE_ENUM = {v: k for k, v in TYPE_NAMES.items()}
SAMPLE = {
    "int32": 42, "int64": 42, "uint32": 42, "uint64": 42, "sint32": -5, "sint64": -5,
    "fixed32": 7, "fixed64": 7, "sfixed32": -7, "sfixed64": -7, "bool": True,
    "string": "abc", "bytes": b"abc", "float": 1.5, "double": 1.5,
}


def wire_matrix() -> dict:
    from google.protobuf import descriptor_pool, message_factory
    pairs = [
        ("int32", "int64"), ("uint32", "uint64"), ("int64", "uint64"), ("int32", "bool"),
        ("sint32", "sint64"), ("fixed32", "sfixed32"), ("fixed64", "sfixed64"),
        ("string", "bytes"), ("bytes", "string"),
        ("int32", "fixed32"), ("string", "int32"), ("int32", "string"),
        ("float", "double"), ("int32", "double"), ("bool", "double"),
        ("fixed32", "float"), ("double", "fixed64"),
    ]
    rows = []
    matches = 0
    for old_t, new_t in pairs:
        pool = descriptor_pool.DescriptorPool()
        pool.Add(_make_fd("old.v1", "M", TYPE_ENUM[old_t]))
        pool.Add(_make_fd("new.v1", "M", TYPE_ENUM[new_t]))
        old_cls = message_factory.GetMessageClass(pool.FindMessageTypeByName("old.v1.M"))
        new_cls = message_factory.GetMessageClass(pool.FindMessageTypeByName("new.v1.M"))
        msg = old_cls()
        setattr(msg, "a", SAMPLE[old_t])
        data = msg.SerializeToString()
        try:
            parsed = new_cls()
            parsed.ParseFromString(data)
            parse_ok = True
            value = getattr(parsed, "a")
            same_value = value == SAMPLE[new_t] or value == SAMPLE[old_t]
        except Exception:
            parse_ok = False
            same_value = False
        predicted = classify_pair(old_t, new_t)
        if predicted in ("same", "rollout"):
            agree = parse_ok
        else:
            agree = (not parse_ok) or (not same_value)
        matches += int(agree)
        rows.append({"old": old_t, "new": new_t, "predicted": predicted,
                     "parse_ok": parse_ok, "value_preserved": same_value, "agree": agree})
    return {"total": len(rows), "matches": matches, "rows": rows}


# ---------------------------------------------------------------------- 실행


def run_corpus(corpus: Path, pydeps: Path, cloud_sample: int = 220, max_files: int = 900) -> dict:
    t0 = time.perf_counter()
    items = collect(corpus, cloud_sample)
    # 그룹별로 protoc 컴파일
    groups: dict[tuple, list[dict]] = {}
    for it in items:
        groups.setdefault(tuple(it["includes"]), []).append(it)
    all_snaps: dict[str, dict] = {}
    all_failures: list[dict] = []
    tmp = Path(tempfile.mkdtemp(prefix="proto-crosscheck-"))
    compiled = 0
    for includes, group_items in groups.items():
        if compiled >= max_files:
            break
        chunk = group_items[: max_files - compiled]
        snaps, fails = compile_group(chunk, pydeps, tmp)
        all_snaps.update(snaps)
        all_failures.extend(fails)
        compiled += len(chunk)
    protoc_ms = (time.perf_counter() - t0) * 1000

    # 우리 모델
    bundle = Bundle()
    for it in items:
        try:
            text = it["abs"].read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if it["key"] not in bundle.sources:
            bundle.sources[it["key"]] = text
        if it["key"] not in all_snaps:
            continue
    build(bundle)

    compared = 0
    counts_match = 0
    fields_compared = 0
    fields_match = 0
    mismatches: list[dict] = []
    counts_mismatch_files = 0
    for key, theirs in all_snaps.items():
        info = bundle.model.files.get(key)
        if info is None:
            mismatches.append({"file": key, "kind": "our-parse-failed"})
            continue
        ours = our_snapshot(info)
        cmp = compare_file(key, ours, theirs)
        compared += 1
        counts_match += int(cmp["counts_match"])
        counts_mismatch_files += int(not cmp["counts_match"])
        fields_compared += cmp["fields_compared"]
        fields_match += cmp["fields_match"]
        if len(mismatches) < 60:
            mismatches.extend(cmp["mismatches"][: max(0, 60 - len(mismatches))])
    total_mismatch_count = counts_mismatch_files + sum(1 for m in mismatches if m.get("kind") not in ("counts",))
    # parse agreement over compiled+failed file set
    attempted = compared + len(all_failures)
    our_parse_errors = [k for k in (set(all_snaps) | {f["file"] for f in all_failures})
                        if k not in bundle.model.files]
    parse_agree = len(all_snaps) - len(our_parse_errors) + sum(
        1 for f in all_failures if f["file"] in bundle.model.files and False)  # protoc 실패는 의미 오류일 수 있어 따로 셈
    broken = broken_fixtures(pydeps, tmp)
    wire = wire_matrix()
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "corpus_dir": str(corpus),
        "protoc_version": _protoc_version(pydeps),
        "files_attempted": attempted,
        "protoc_compiled": len(all_snaps),
        "protoc_failed": len(all_failures),
        "protoc_failure_samples": all_failures[:10],
        "our_parse_errors_among_compiled": len(our_parse_errors),
        "our_parse_error_samples": our_parse_errors[:10],
        "files_compared": compared,
        "counts_match_files": counts_match,
        "counts_mismatch_files": counts_mismatch_files,
        "fields_compared": fields_compared,
        "fields_match": fields_match,
        "field_match_rate": round(fields_match / fields_compared, 6) if fields_compared else 0.0,
        "mismatch_samples": mismatches[:40],
        "mismatch_total_sampled": len(mismatches),
        "protoc_ms": round(protoc_ms, 1),
        "model_counts": model_counts(bundle.model),
        "broken_fixtures": broken,
        "wire_matrix": {"total": wire["total"], "matches": wire["matches"], "rows": wire["rows"]},
    }


def _protoc_version(pydeps: Path) -> str:
    proc = subprocess.run([sys.executable, "-m", "grpc_tools.protoc", "--version"],
                          capture_output=True, text=True, env=_protoc_env(pydeps), timeout=60)
    return proc.stdout.strip() or proc.stderr.strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="protoc·google.protobuf 동적 메시지와 대조")
    parser.add_argument("--corpus", default="/workspace/.tmp-day43/corpus")
    parser.add_argument("--out", default=str(ROOT / "work" / "crosscheck.json"))
    parser.add_argument("--pydeps", default=DEFAULT_PYDEPS)
    parser.add_argument("--cloud-sample", type=int, default=220)
    parser.add_argument("--max-files", type=int, default=900)
    args = parser.parse_args(argv)
    pydeps = Path(args.pydeps)
    if not pydeps.exists():
        raise SystemExit(f"grpcio-tools 가 없습니다: {pydeps} — pip install --target {pydeps} grpcio-tools")
    report = run_corpus(Path(args.corpus), pydeps, cloud_sample=args.cloud_sample, max_files=args.max_files)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"protoc {report['protoc_version']} — 파일 {report['files_attempted']}개 시도 · "
          f"컴파일 {report['protoc_compiled']} · 실패 {report['protoc_failed']}")
    print(f"우리 파싱 실패(컴파일된 파일 중) {report['our_parse_errors_among_compiled']} · "
          f"비교 파일 {report['files_compared']} · 수치 일치 {report['counts_match_files']}")
    print(f"필드 비교 {report['fields_compared']:,} · 일치 {report['fields_match']:,} "
          f"({report['field_match_rate'] * 100:.3f}%) · 불일치 표본 {report['mismatch_total_sampled']}")
    print(f"구문 오류 픽스처 일치 {sum(1 for x in report['broken_fixtures']['syntax'] if x['agree'])}/"
          f"{len(report['broken_fixtures']['syntax'])} · 의미 오류 픽스처 {sum(1 for x in report['broken_fixtures']['semantic'] if x['agree'])}/"
          f"{len(report['broken_fixtures']['semantic'])}")
    print(f"와이어 행렬 일치 {report['wire_matrix']['matches']}/{report['wire_matrix']['total']}")
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
