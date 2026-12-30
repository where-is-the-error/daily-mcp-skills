"""CPE 2.3 formatted string 검사 — `cpe:2.3:part:vendor:product:version:update:...` 13칸."""

from __future__ import annotations

CPE_FIELDS = 13
PARTS = {"a", "o", "h", "*", "-"}


def split_cpe(s: str) -> list[str]:
    """이스케이프(\\:)를 지키며 ':' 로 나눈다."""
    fields: list[str] = []
    cur: list[str] = []
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "\\" and i + 1 < len(s):
            cur.append(s[i:i + 2])
            i += 2
            continue
        if ch == ":":
            fields.append("".join(cur))
            cur = []
            i += 1
            continue
        cur.append(ch)
        i += 1
    fields.append("".join(cur))
    return fields


def check_cpe(s: str) -> tuple[bool, str]:
    """(맞는가, 이유)."""
    if not isinstance(s, str) or not s:
        return False, "비어 있다"
    if " " in s:
        return False, "공백이 있다"
    parts = split_cpe(s)
    if len(parts) != CPE_FIELDS:
        return False, f"칸이 {len(parts)}개 — CPE 2.3 formatted string 은 13칸"
    if parts[0] != "cpe" or parts[1] != "2.3":
        return False, "cpe:2.3: 으로 시작하지 않는다"
    if parts[2] not in PARTS:
        return False, f"part 가 {parts[2]!r} — a·o·h·*·- 만"
    if parts[3] in ("",) or parts[4] in ("",):
        return False, "vendor·product 가 비었다"
    for i, f in enumerate(parts[5:], start=5):
        if f.startswith("\\") and f.endswith("\\") and len(f) == 2:
            return False, f"{i}번째 칸의 이스케이프가 잘못됐다"
        if f.count("\\") % 2 == 1 and not f.endswith("\\\\"):
            # 홀수 백슬래시는 다음 글자를 이스케이프한다 — 끝의 홀수는 오류
            if not f.endswith("\\"):
                return False, f"{i}번째 칸의 백슬래시가 짝이 안 맞는다"
    return True, ""


def parse_cpe(s: str) -> dict | None:
    ok, _ = check_cpe(s)
    if not ok:
        return None
    p = split_cpe(s)
    names = ["part", "vendor", "product", "version", "update", "edition", "language",
             "sw_edition", "target_sw", "target_hw", "other"]
    return dict(zip(names, p[2:]))
