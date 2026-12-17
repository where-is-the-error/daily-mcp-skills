"""세션 — 연 폰트·사이트·감사를 한자리에 두고, 고친 뒤 스스로 다시 재게 한다.

`write_fixed` 는 새 CSS 를 쓰고 **그 파일을 다시 읽어** 감사한다. 같은 글·같은 폰트로 다시 재므로
점수가 오른 이유가 CSS 뿐임을 확인할 수 있다(폰트 파일은 건드리지 않는다).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import audit as audit_mod
from . import css as css_mod
from . import fix as fix_mod
from . import report
from . import text as text_mod
from .face import Face
from .site import Site


@dataclass
class Workspace:
    face: Face | None = None
    site: Site | None = None
    audit: audit_mod.Audit | None = None
    text: str = ""
    writes: list[dict] = field(default_factory=list)

    # ---------------------------------------------------------------- 열기
    def open_font(self, path: str) -> Face:
        face = Face.load(path)
        self.face = face
        return face

    def open_site(self, css_path: str, text: str = "", html_path: str | None = None,
                  base_dir: str | None = None) -> Site:
        site = Site.load(css_path, text=text, html_path=html_path, base_dir=base_dir)
        self.site = site
        self.text = text
        self.audit = audit_mod.audit_site(site)
        return site

    def needs_site(self) -> Site:
        if self.site is None:
            raise ValueError("사이트를 먼저 여세요 (open_site)")
        return self.site

    def needs_audit(self) -> audit_mod.Audit:
        if self.audit is None:
            self.audit = audit_mod.audit_site(self.needs_site())
        return self.audit

    # ---------------------------------------------------------------- 다시 재기
    def reaudit(self, css_path: str) -> audit_mod.Audit:
        site = Site.load(css_path, text=self.site.text_source if self.site else "",
                         html_path=self.site.html_path if self.site else None,
                         base_dir=self.site.base_dir if self.site else None)
        return audit_mod.audit_site(site)

    def write_fixed(self, out_path: str, display: str = "swap") -> dict:
        site = self.needs_site()
        before = self.needs_audit()
        target, changes = fix_mod.write_css(site, out_path, display=display)
        after = self.reaudit(str(target))
        comparison = before.compare(after)
        record = {"path": str(target), "changes": changes, "comparison": comparison,
                  "before": before.summary(), "after": after.summary()}
        self.writes.append(record)
        return record

    def write_required(self, out_path: str) -> str:
        return str(fix_mod.write_required_chars(self.needs_site(), out_path))

    def plan_text(self) -> str:
        return fix_mod.plan_text(self.needs_audit())

    def audit_text(self, per_area: int = 6) -> str:
        return report.audit_report(self.needs_audit(), per_area=per_area)

    def compare_text(self, other_css: str, text: str = "") -> str:
        site = self.needs_site()
        other = Site.load(other_css, text=text or site.text_source,
                          html_path=site.html_path, base_dir=site.base_dir)
        after = audit_mod.audit_site(other)
        diff = self.needs_audit().compare(after)
        lines = [f"전 {diff['before_score']}/100 {diff['before_verdict']} → "
                 f"후 {diff['after_score']}/100 {diff['after_verdict']}"]
        if diff["fixed"]:
            lines.append(f"사라진 규칙 {len(diff['fixed'])}종: " + ", ".join(diff["fixed"][:10]))
        if diff["remaining"]:
            lines.append(f"남은 규칙 {len(diff['remaining'])}종: " + ", ".join(diff["remaining"][:10]))
        if diff["appeared"]:
            lines.append("새로 생긴 규칙: " + ", ".join(diff["appeared"]))
        return "\n".join(lines)


def compare_faces(left: Face, right: Face) -> str:
    def set_of(face: Face) -> set[int]:
        return set(face.cmap.mapping) if face.cmap else set()

    a, b = set_of(left), set_of(right)
    lines = [
        f"{left.path} ↔ {right.path}",
        f"글자 {len(a)} ↔ {len(b)} · 공통 {len(a & b)} · 왼쪽만 {len(a - b)} · 오른쪽만 {len(b - a)}",
        f"UPM {left.upm} ↔ {right.upm} · 글리프 {left.maxp.num_glyphs if left.maxp else '?'}"
        f" ↔ {right.maxp.num_glyphs if right.maxp else '?'}",
        f"무게 {left.weight_class} ↔ {right.weight_class} · fsType "
        f"{left.fs_type} ↔ {right.fs_type}",
    ]
    if a - b:
        lines.append("왼쪽에만: " + text_mod.sample(sorted(a - b), 10))
    if b - a:
        lines.append("오른쪽에만: " + text_mod.sample(sorted(b - a), 10))
    return "\n".join(lines)


def overview() -> str:
    from .rules import AREA_LABEL, catalog_counts

    counts = catalog_counts()
    area_lines = "\n".join(f"  {area}: {count}종 — {AREA_LABEL[area].split(' — ')[1]}"
                           for area, count in counts.items())
    return (
        "font-guard — 웹폰트를 올리기 전에 '이 글자가 나오는지, 이 라이선스로 되는지'를 재는 MCP.\n"
        f"규칙 {sum(counts.values())}종 (일곱 영역)\n{area_lines}\n"
        "점수: 막음 -25 · 주의 -8 · 참고 0. 판정: 막음이 있으면 보류.\n"
        "툴: open_font · font_report · open_site · audit_site · coverage_report · license_report ·\n"
        "     metrics_report · weight_report · glyph_report · write_fixed_css · write_required_chars ·\n"
        "     fix_plan · compare_css · compare_fonts · rule_catalog · explain_rule · site_report · overview\n"
        "한계: CFF 윤곽·WOFF2 변형 glyf 의 빈 글리프, 화면에 그려진 디자인 품질, 라이선스의 법적 해석은\n"
        "     판정하지 않습니다. 원격 URL 폰트는 받아오지 않습니다(경로만 알려 줍니다)."
    )
