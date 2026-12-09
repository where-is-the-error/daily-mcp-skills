#!/usr/bin/env python3
"""schema.org 공식 배포본 → `index_guard/data/vocab.json`.

    python3 tools/build_vocab.py                    # https://schema.org/version/latest/schemaorg-current-https.jsonld
    python3 tools/build_vocab.py --source file.jsonld --out index_guard/data/vocab.json

우리가 쓰는 것은 **어휘 그 자체**다. 타입 932개·속성 1,538개의 이름·상속·폐기 여부만 남기고
설명은 200자로 자른다. 판정 로직은 하나도 여기 없고, 이 파일은 '무엇이 존재하는가'만 담는다.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

SOURCE = "https://schema.org/version/latest/schemaorg-current-https.jsonld"
OUT = Path(__file__).resolve().parent.parent / "index_guard" / "data" / "vocab.json"
COMMENT = 200


def _name(node: dict) -> str | None:
    ident = str(node.get("@id", ""))
    return ident[7:] if ident.startswith("schema:") else None


def _text(value) -> str:
    """설명은 문자열이거나 언어별 리터럴(`{"@language": …, "@value": …}`)이다."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return str(value.get("@value") or "")
    if isinstance(value, list):
        for item in value:
            text = _text(item)
            if text:
                return text
    return ""


def _refs(node, key: str) -> list[str]:
    value = node.get(key)
    if value is None:
        return []
    items = value if isinstance(value, list) else [value]
    out = []
    for item in items:
        if isinstance(item, dict):
            name = _name(item)
            if name:
                out.append(name)
    return out


def build(payload: dict) -> dict:
    graph = [n for n in payload.get("@graph", []) if str(n.get("@id", "")).startswith("schema:")]
    types: dict[str, dict] = {}
    properties: dict[str, dict] = {}
    for node in graph:
        name = _name(node)
        if not name:
            continue
        kind = node.get("@type")
        if kind == "rdfs:Class":
            types[name] = {
                "supers": _refs(node, "rdfs:subClassOf"),
                "supersededBy": (_refs(node, "schema:supersededBy") or [None])[0],
                "comment": _text(node.get("rdfs:comment"))[:COMMENT],
            }
        elif kind == "rdf:Property":
            properties[name] = {
                "domains": _refs(node, "schema:domainIncludes"),
                "ranges": _refs(node, "schema:rangeIncludes"),
                "supersededBy": (_refs(node, "schema:supersededBy") or [None])[0],
                "comment": _text(node.get("rdfs:comment"))[:COMMENT],
            }
    return {
        "source": SOURCE,
        "context": payload.get("@context") if isinstance(payload.get("@context"), str) else "https://schema.org",
        "types": dict(sorted(types.items())),
        "properties": dict(sorted(properties.items())),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", default=SOURCE, help="JSON-LD URL 또는 파일 경로")
    parser.add_argument("--out", default=str(OUT))
    args = parser.parse_args(argv)

    if args.source.startswith(("http://", "https://")):
        request = urllib.request.Request(args.source, headers={"User-Agent": "index-guard/0.1"})
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read().decode("utf-8")
    else:
        raw = Path(args.source).read_text(encoding="utf-8")

    vocab = build(json.loads(raw))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(vocab, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"types {len(vocab['types'])} · properties {len(vocab['properties'])} · {out} "
          f"({out.stat().st_size / 1024:.0f} KB)", file=sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
