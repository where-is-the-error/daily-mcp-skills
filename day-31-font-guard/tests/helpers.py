"""테스트 도우미 — 사이트를 만들고, 어떤 규칙이 걸렸는지 모은다."""

from __future__ import annotations

import shutil
from pathlib import Path

from font_guard import rules as rules_mod
from font_guard.audit import audit_site
from font_guard.site import Site


def build(tmp_path: Path, css: str, fonts: dict[str, Path] | None = None,
          text: str = "", html: str | None = None, name: str = "fonts.css") -> Site:
    for relative, source in (fonts or {}).items():
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    css_path = tmp_path / name
    css_path.write_text(css, encoding="utf-8")
    html_path = None
    if html is not None:
        html_path = tmp_path / "index.html"
        html_path.write_text(html, encoding="utf-8")
    return Site.load(css_path, text=text, html_path=str(html_path) if html_path else None)


def rules_of(tmp_path: Path, css: str, **kwargs) -> set[str]:
    return set(audit_site(build(tmp_path, css, **kwargs)).rules_hit())


def face_rule(css: str, **kwargs) -> str:
    """자주 쓰는 모양 — CSS 문자열을 짧게 만든다."""
    src = kwargs.pop("src", "url('fonts/a.woff2') format('woff2')")
    extra = "".join(f"{key.replace('_', '-')}: {value}; " for key, value in kwargs.items())
    return (f"@font-face {{ font-family: 'Test Sans'; src: {src}; {extra}}}\n"
            "body { font-family: 'Test Sans', system-ui, sans-serif; }\n")


ALL_RULES = sorted(rules_mod.RULES)
