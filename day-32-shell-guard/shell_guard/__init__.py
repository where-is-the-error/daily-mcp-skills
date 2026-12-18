"""shell-guard — 실행하기 전에 셸 스크립트가 실제로 무엇을 하는지 재는 MCP."""

from .audit import Audit, Finding, audit, audit_file
from .fix import Comparison, FixResult, compare, fix
from .parser import Script, Segment, parse

__all__ = ["Audit", "Finding", "audit", "audit_file", "Comparison", "FixResult",
           "compare", "fix", "Script", "Segment", "parse"]
__version__ = "0.1.0"
