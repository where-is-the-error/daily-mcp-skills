"""index-guard — 올리기 전에 '검색이 이 글을 아는지' 재는 MCP.

공개 스킬 둘을 섞었다.
· mugoosse/sitemap-mcp-server (MIT) — 사이트맵을 표로 읽고 구조를 세는 태도
· Theycallmeholla/schema-org-mcp (MIT) — schema.org 어휘를 캐시하고 '모르는 이름'을 말하는 태도
새로 더한 것은 그 사이의 질문이다: 이 URL 이 발견되고(사이트맵), 허락되고(robots·meta),
무엇으로 이해되는가(JSON-LD) — 그리고 세 층이 서로 같은 주소를 가리키는가.
"""

from .audit import audit_site, compare, resolve
from .loader import load_site
from .vocab import load_vocab

__all__ = ["audit_site", "compare", "resolve", "load_site", "load_vocab", "__version__"]
__version__ = "0.1.0"
