"""ics-guard — 캘린더 초대(.ics)를 보내기·가져오기 전에 '이 반복이 실제로 언제인지' 재는 MCP.

RFC 5545 파서·반복 엔진·VTIMEZONE 시간대를 직접 구현했다(런타임 의존성은 mcp 뿐).
원본 파일은 읽기만 하고, 고친 결과는 새 파일로 쓴 뒤 스스로 다시 잰다.
"""

from .audit import Audit, audit_bytes, audit_file, audit_text, evaluate
from .occurrences import Occurrence, expand_calendar, zone_matrix

__all__ = [
    "Audit", "audit_bytes", "audit_file", "audit_text", "evaluate",
    "Occurrence", "expand_calendar", "zone_matrix",
]
__version__ = "0.1.0"
