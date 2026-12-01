"""subtitle-guard — 올리기 전에 자막이 읽히는지 재고, 시간과 줄만 고친다."""

from .audit import audit, report_text
from .compare import compare
from .fix import plan
from .models import Cue, Scene, Subtitle
from .parse import parse_file, parse_text
from .profiles import FILM, PROFILES, SHORTS, VERTICAL, detect, resolve

__all__ = [
    "audit", "report_text", "compare", "plan", "Cue", "Scene", "Subtitle",
    "parse_file", "parse_text", "FILM", "VERTICAL", "SHORTS", "PROFILES", "detect", "resolve",
]

__version__ = "0.1.0"
