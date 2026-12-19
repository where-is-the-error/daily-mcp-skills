"""qr-guard — 인쇄·게시하기 전에 이 QR 코드가 실제로 찍히는지 재는 MCP."""

from .audit import Audit, Finding, audit_image, audit_text, evaluate
from .encoder import Symbol, encode
from .fix import FixResult, compare_audits, fix_plan, print_plan, write_fixed_image
from .payload import PayloadInfo, analyze_payload, build_payload
from .reader import ReaderResult, read_image

__all__ = ["Audit", "Finding", "Symbol", "FixResult", "PayloadInfo", "ReaderResult",
           "audit_image", "audit_text", "evaluate", "encode", "compare_audits", "fix_plan",
           "print_plan", "write_fixed_image", "analyze_payload", "build_payload", "read_image"]
__version__ = "0.1.0"
