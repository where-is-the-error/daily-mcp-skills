"""지구 위의 계산 — 거리·방위·단순화. 외부 라이브러리 없이.

모든 거리는 **미터**다. 위경도는 WGS84 도(degree) 그대로 받는다.

지구는 구로 본다(반지름 6,371,008.8 m — IUGG 평균). 타원체가 아니므로
위도 60°에서 동서 거리는 실제보다 최대 0.3% 크게 나온다. GPX 를 '집이 드러나는가'
판단하는 데는 충분하고, 그 오차는 README 한계에 적혀 있다.
"""

from __future__ import annotations

import math

EARTH_RADIUS_M = 6371008.8


def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """두 점 사이 대권 거리(m)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(a)))


def distance_3d(lat1, lon1, ele1, lat2, lon2, ele2) -> float:
    """수평 거리와 고도차를 합친 거리(m). 고도가 없으면 2D."""
    flat = haversine(lat1, lon1, lat2, lon2)
    if ele1 is None or ele2 is None:
        return flat
    return math.hypot(flat, ele2 - ele1)


def bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """1 → 2 방위(도, 0=북, 90=동)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def compass(deg: float) -> str:
    """방위 → 한글 8방위."""
    names = ["북", "북동", "동", "남동", "남", "남서", "서", "북서"]
    return names[int((deg + 22.5) % 360 // 45)]


def project(lat0: float, lon0: float, lat: float, lon: float) -> tuple[float, float]:
    """기준점 근처를 평면(m)으로 펴 본다 — 짧은 거리(수 km)에서 오차 무시할 만하다."""
    x = math.radians(lon - lon0) * math.cos(math.radians(lat0)) * EARTH_RADIUS_M
    y = math.radians(lat - lat0) * EARTH_RADIUS_M
    return x, y


def _segment_distance(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def simplify(points: list[tuple[float, float]], tolerance_m: float) -> list[int]:
    """Douglas–Peucker — 남길 점의 인덱스. 처음·끝은 항상 남는다.

    `tolerance_m` 는 "원래 선에서 이만큼 벗어나도 된다"는 뜻이다. 결과는
    실제 최대 편차를 다시 재서 보고하므로(scrub 쪽), 말한 값과 다른지 확인할 수 있다.
    """
    n = len(points)
    if n <= 2:
        return list(range(n))
    lat0, lon0 = points[0]
    flat = [project(lat0, lon0, lat, lon) for lat, lon in points]
    keep = [False] * n
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        lo, hi = stack.pop()
        if hi <= lo + 1:
            continue
        ax, ay = flat[lo]
        bx, by = flat[hi]
        best, index = -1.0, -1
        for i in range(lo + 1, hi):
            d = _segment_distance(flat[i][0], flat[i][1], ax, ay, bx, by)
            if d > best:
                best, index = d, i
        if index >= 0 and best > tolerance_m:
            keep[index] = True
            stack.append((lo, index))
            stack.append((index, hi))
    return [i for i, kept in enumerate(keep) if kept]


def max_deviation(points: list[tuple[float, float]], kept: list[int]) -> float:
    """단순화 결과가 원래 선에서 벗어난 최대 거리(m) — 자기 검증용."""
    if len(kept) < 2:
        return 0.0
    lat0, lon0 = points[0]
    flat = [project(lat0, lon0, lat, lon) for lat, lon in points]
    worst = 0.0
    for left, right in zip(kept, kept[1:]):
        ax, ay = flat[left]
        bx, by = flat[right]
        for i in range(left + 1, right):
            worst = max(worst, _segment_distance(flat[i][0], flat[i][1], ax, ay, bx, by))
    return worst


def bbox(points: list[tuple[float, float]]) -> tuple[float, float, float, float] | None:
    if not points:
        return None
    lats = [p[0] for p in points]
    lons = [p[1] for p in points]
    return min(lats), min(lons), max(lats), max(lons)


def crosses_antimeridian(lons: list[float]) -> bool:
    """경도가 ±180 을 넘나드는가 — 거리·경계 상자가 이상해지는 자리."""
    return bool(lons) and (max(lons) - min(lons)) > 180.0


def grid_key(lat: float, lon: float, decimals: int = 3) -> str:
    """같은 칸인지 보는 열쇠. 소수 3자리 ≈ 위도 110 m · 경도 88 m(위도 37°)."""
    return f"{round(lat, decimals):.{decimals}f},{round(lon, decimals):.{decimals}f}"


def pretty_distance(meters: float) -> str:
    if meters < 1000:
        return f"{meters:.0f}m"
    return f"{meters / 1000:.1f}km"


def pretty_duration(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}시간 {minutes}분"
    if minutes:
        return f"{minutes}분 {secs}초"
    return f"{secs}초"
