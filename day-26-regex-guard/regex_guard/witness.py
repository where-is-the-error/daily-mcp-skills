"""공격 문자열 — 폭발을 실제로 일으키는 입력을 찾아 재 본다.

정적 후보가 '겹친다'고 말해도, 그 겹침을 건드리는 입력이 없으면 느려지지 않는다.
그래서 후보에서 문자열을 만들어 **짧게 재 보고**, 느려지는 것만 골라 길이를 늘려 간다.
끝까지 느려지지 않으면 '측정된 폭발 없음'이라고 쓴다 — 추측으로 취약하다 하지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import ast, measure, risk
from .charset import CharSet

LENGTHS = (16, 64, 256, 1024, 4096)
PROBE_LENGTH = 24
PROBE_TIMEOUT = 0.03


def _relevant_chars(candidate: risk.Candidate | None, parsed: ast.Parsed) -> list[str]:
    chars: list[str] = []
    if candidate is not None:
        chars.extend(candidate.loop.samples(4))
    chars.extend(ast.alphabet(parsed.root).samples(4))
    for ch in "a0 _-.":
        chars.append(ch)
    out: list[str] = []
    for ch in chars:
        if ch and ch not in out:
            out.append(ch)
    return out[:5]


def _killers(loop: CharSet) -> list[str]:
    out = []
    for ch in risk.KILLERS:
        if not loop.contains(ord(ch)):
            out.append(ch)
    for ch in "!@#%&*(":
        if not loop.contains(ord(ch)) and ch not in out:
            out.append(ch)
    return out[:4]


def attack_strings(parsed: ast.Parsed, candidate: risk.Candidate | None = None,
                   lengths: tuple[int, ...] = LENGTHS) -> list[str]:
    """폭발을 노리는 입력 후보들 (중복 제거, 긴 것부터)."""
    root = parsed.root
    target = None
    if candidate is not None:
        nodes = list(ast.walk(root))
        if 0 <= candidate.index < len(nodes):
            target = nodes[candidate.index]
    prefix = ast.prefix_example(root, target) if target is not None else ""
    loop = candidate.loop if candidate is not None else ast.alphabet(root)
    chars = _relevant_chars(candidate, parsed)
    killers = _killers(loop)

    out: list[str] = []
    for size in sorted(lengths, reverse=True):
        for ch in chars[:3]:
            for killer in killers[:2]:
                out.append(prefix + ch * size + killer)
            out.append(prefix + ch * size)
        if len(chars) >= 2:
            for killer in killers[:1]:
                out.append(prefix + (chars[0] + chars[1]) * (size // 2) + killer)
    base = ast.example(root)
    for killer in killers[:2]:
        out.append(base + killer)

    seen: set[str] = set()
    unique = []
    for text in out:
        if text not in seen:
            seen.add(text)
            unique.append(text)
    return unique


@dataclass
class Probe:
    text: str
    run: measure.Run


def probe(parsed: ast.Parsed, where: str = "search", candidate: risk.Candidate | None = None,
          timeout: float = PROBE_TIMEOUT, limit: int = 14) -> list[Probe]:
    """후보 문자열을 짧은 입력으로 한 번씩 재 본다."""
    method = risk.method_for(where)
    results: list[Probe] = []
    for text in attack_strings(parsed, candidate, lengths=(PROBE_LENGTH,))[:limit]:
        results.append(Probe(text, measure.run_once(parsed.pattern, parsed.flags, text,
                                                    timeout=timeout, method=method)))
    return results


def worst(parsed: ast.Parsed, where: str = "search", candidate: risk.Candidate | None = None,
          timeout: float = measure.DEFAULT_TIMEOUT, lengths: tuple[int, ...] = LENGTHS) -> measure.Curve:
    """가장 느려진 후보 하나를 골라 길이 곡선을 잰다."""
    method = risk.method_for(where)
    if candidate is not None:
        probes = probe(parsed, where=where, candidate=candidate, timeout=min(timeout, PROBE_TIMEOUT))
    else:
        probes = []
        for found in (risk.candidates(parsed) or [None])[:4]:
            probes.extend(probe(parsed, where=where, candidate=found,
                                timeout=min(timeout, PROBE_TIMEOUT), limit=8))
        probes.extend(probe(parsed, where=where, candidate=None,
                            timeout=min(timeout, PROBE_TIMEOUT), limit=6))
    scored = [p for p in probes if p.run.timed_out or (p.run.seconds or 0) > 0.0008]
    scored.sort(key=lambda p: (1 if p.run.timed_out else 0, p.run.seconds or 0), reverse=True)
    picks = [p.text for p in scored[:2]]
    if not picks:
        picks = [p.text for p in probes[:1]]
    curves: list[measure.Curve] = []
    for text in picks:
        curves.append(measure.curve(
            parsed.pattern, parsed.flags,
            lambda n, text=text: _resize(text, n),
            lengths=lengths, timeout=timeout, method=method,
        ))
    best = measure.longer_of(curves)
    if best is None:  # pragma: no cover - 방어
        return measure.Curve(runs=[], cls="unknown", method=method)
    if picks:
        best.witness = picks[0] if best.slope == 0 else best.witness
    return best


def _resize(text: str, n: int) -> str:
    """이미 만든 입력의 '반복 부분'을 n 글자로 늘리거나 줄인다 (끝의 killer 는 유지)."""
    if n <= 0:
        return ""
    if len(text) == n:
        return text
    if len(text) > n:
        return text[:n]
    if not text:
        return "a" * n
    killer = text[-1]
    body = text[:-1]
    fill = body[-1] if body else "a"
    return body + fill * (n - len(text)) + killer


def describe(curve: measure.Curve) -> str:
    if curve.cls == "timeout":
        run = curve.worst()
        size = run.length if run else 0
        return f"{size}글자에서 {curve.witness and len(curve.witness)}글자 입력이 제한 시간을 넘김"
    if curve.cls == "error":  # pragma: no cover
        return "매칭 오류 — 측정 불가"
    times = [r.seconds for r in curve.runs if r.status == "ok" and r.seconds is not None]
    if not times:
        return "측정값 없음"
    if curve.cls == "fast":
        return f"{len(curve.witness)}글자까지 최대 {max(times) * 1000:.1f}ms — 측정된 폭발 없음"
    return (f"입력 {curve.runs[-2].length}→{curve.runs[-1].length}글자에 "
            f"{(curve.runs[-1].seconds or 0) / max(curve.runs[-2].seconds or 1e-9, 1e-9):.1f}배 "
            f"({curve.cls}, 기울기 {curve.slope:.1f})")
