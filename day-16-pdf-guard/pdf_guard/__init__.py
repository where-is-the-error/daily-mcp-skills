"""pdf-guard — 보내기 전에 PDF 가 '무엇을 같이 보내는지' 잰다.

파일에서 사실만 뽑고(inspect), 규칙으로 재고(rules), 필요하면 진짜로 지운다(redact).
"""

from __future__ import annotations

__version__ = "0.1.0"

from .model import DocFacts, HiddenText, SecretHit
from .inspect import inspect, render_page
from .rules import Options, Report, evaluate, catalog, explain
from .redact import plan, apply_plan, plan_text

__all__ = [
    "__version__",
    "DocFacts",
    "HiddenText",
    "SecretHit",
    "inspect",
    "render_page",
    "Options",
    "Report",
    "evaluate",
    "catalog",
    "explain",
    "plan",
    "apply_plan",
    "plan_text",
]
