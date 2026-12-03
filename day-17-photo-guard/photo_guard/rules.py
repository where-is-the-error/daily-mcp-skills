"""규칙 — 사진을 보내기 전에 '같이 가는 것'을 센다.

규칙마다 세 가지를 함께 적는다.
  · lesson  — 왜 문제인가 (화면에 안 보이는데 파일에는 있다)
  · fine_when — 문제가 아닌 때 (오탐을 줄이려고)
  · fix     — 지울 것인지, 남길 것인지

심각도는 셋: block(막음) · warn(주의) · info(참고). 점수는 audit.py 가 매긴다.
지우기가 기본으로 남기는 것(ICC 색 프로파일, Adobe APP14)은 info 로 적고
`keep=True` 로 표시한다 — '지웠더니 색이 바뀌었다'를 만들지 않기 위해서다.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass, field

from .model import Photo

SEVERITY_WEIGHT = {"block": 20, "warn": 6, "info": 1}
SEVERITY_ORDER = {"block": 0, "warn": 1, "info": 2}
DOMAINS = {
    "위치": "위치", "사람": "사람", "기기": "기기", "시간": "시간",
    "사본": "사본", "편집": "편집 이력", "형식": "형식·색",
}


@dataclass(frozen=True)
class Rule:
    id: str
    domain: str
    severity: str
    title: str
    lesson: str
    fine_when: str
    fix: str
    keep: bool = False


@dataclass
class Finding:
    rule: Rule
    where: str
    detail: str
    sample: str = ""

    @property
    def severity(self) -> str:
        return self.rule.severity


def _r(rid, domain, severity, title, lesson, fine_when, fix, keep=False) -> Rule:
    return Rule(rid, domain, severity, title, lesson, fine_when, fix, keep)


CATALOG: tuple[Rule, ...] = (
    # ── 위치 ──────────────────────────────────────────────────────────
    _r("gps-exif", "위치", "block", "EXIF 에 위경도",
       "집·회사에서 찍은 사진이면 그 좌표가 파일에 그대로 들어 있습니다. 화면에는 안 보입니다.",
       "좌표가 없는 사진, 또는 애초에 공개할 장소 사진.", "EXIF GPS IFD 를 지웁니다."),
    _r("gps-xmp", "위치", "block", "XMP 에 위경도",
       "XMP 는 EXIF 와 다른 칸이라, EXIF 만 지우는 도구로는 이 좌표가 남습니다.",
       "XMP 에 좌표가 없을 때.", "XMP 패킷을 지웁니다 — 좌표를 따로 고치지는 않습니다."),
    _r("gps-extended-xmp", "위치", "block", "확장 XMP 에 위경도",
       "큰 XMP 는 여러 APP1 칸으로 나뉘어 들어갑니다. 첫 칸만 지우면 나머지가 남습니다.",
       "확장 XMP 가 없거나 좌표가 없을 때.", "확장 XMP 칸을 모두 지웁니다."),
    _r("gps-both", "위치", "info", "같은 좌표가 두 그릇에",
       "EXIF 와 XMP 양쪽에 좌표가 있습니다 — 하나만 지우면 나머지가 남습니다.",
       "한 그릇에만 좌표가 있을 때.", "남기는 쪽을 정하지 않고 둘 다 지웁니다."),
    _r("gps-altitude", "위치", "warn", "고도",
       "고도는 층수를 어림하게 합니다(지하·고층).",
       "고도 값이 0 이거나 없을 때.", "GPS IFD 와 함께 지웁니다."),
    _r("gps-direction", "위치", "info", "촬영 방향",
       "찍은 방향은 어느 창가에 서 있었는지를 알려 줍니다.",
       "방향 값이 없을 때.", "GPS IFD 와 함께 지웁니다."),
    _r("gps-timestamp", "위치", "info", "GPS 시각(UTC)",
       "촬영 시각이 UTC 로 따로 적혀 있습니다 — 시간대를 계산하면 현지 시각이 됩니다.",
       "GPSDateStamp/GPSTimeStamp 가 없을 때.", "GPS IFD 와 함께 지웁니다."),
    _r("gps-precision", "위치", "info", "좌표 소수점 5자리 이상",
       "소수점 5자리는 약 1m — 건물 안 어느 자리인지도 좁혀집니다.",
       "소수점 4자리 이하(약 10m 이상).", "GPS IFD 와 함께 지웁니다."),
    _r("location-iptc", "위치", "warn", "IPTC 에 도시·장소",
       "사진 agency·신문사 사진은 도시·구역 이름을 IPTC 에 적습니다.",
       "IPTC 장소 필드가 비었을 때.", "APP13(IPTC) 칸을 지웁니다."),
    _r("gps-processing", "위치", "info", "위치를 알아낸 방법",
       "GPSProcessingMethod 는 'GPS 위성'인지 '기지국·와이파이 추정'인지를 적습니다.",
       "GPSProcessingMethod 가 없을 때.", "GPS IFD 와 함께 지웁니다."),
    # ── 사람 ──────────────────────────────────────────────────────────
    _r("owner-name", "사람", "block", "카메라 소유자 이름",
       "CameraOwnerName/OwnerName 은 기기에 입력해 둔 실명입니다.",
       "소유자 필드가 비었을 때.", "EXIF·XMP 칸을 지웁니다."),
    _r("artist-copyright", "사람", "warn", "저작자·저작권 표시",
       "Artist·Copyright·dc:creator 는 이름·이메일·회사를 담습니다.",
       "표시가 비었거나 이름 대신 단체명만 있을 때.", "지우거나, 남길 거면 사용자가 직접 넣습니다."),
    _r("iptc-byline", "사람", "warn", "IPTC 촬영자·연락처",
       "By-line·Credit·Contact 는 사람과 연락처를 그대로 담습니다.",
       "IPTC 사람 필드가 비었을 때.", "APP13(IPTC) 칸을 지웁니다."),
    _r("caption-text", "사람", "warn", "설명·제목 글",
       "Caption·Description·Headline 에는 이름·전화번호·메모가 섞여 있기 쉽습니다.",
       "설명 필드가 비었을 때.", "해당 칸을 지웁니다."),
    _r("user-comment", "사람", "warn", "EXIF UserComment",
       "카메라·편집 앱이 남기는 자유 입력 칸입니다.",
       "UserComment 가 비었을 때.", "EXIF 칸과 함께 지웁니다."),
    _r("keywords", "사람", "info", "IPTC 키워드",
       "키워드에는 '집', '가족', '병원' 같은 사적인 분류가 들어갑니다.",
       "키워드가 없을 때.", "APP13(IPTC) 칸을 지웁니다."),
    # ── 기기 ──────────────────────────────────────────────────────────
    _r("serial-number", "기기", "block", "기기·렌즈 일련번호",
       "일련번호는 '이 사진과 저 사진이 같은 사람 것'을 잇는 데 쓰입니다.",
       "일련번호 필드가 없을 때.", "EXIF 칸을 지웁니다."),
    _r("image-unique-id", "기기", "warn", "ImageUniqueID",
       "사진마다 붙는 고유 ID — 다른 곳에 올린 같은 사진과 짝지을 수 있습니다.",
       "값이 없을 때.", "EXIF 칸을 지웁니다."),
    _r("device-model", "기기", "info", "카메라 기종",
       "기종은 혼자서는 약하지만, 시간·장소와 겹치면 사람을 좁힙니다.",
       "Make·Model 이 없을 때.", "지울 수 있지만, 기종 자체가 취향인 사진은 남겨도 됩니다."),
    _r("device-software", "기기", "info", "기기·앱 소프트웨어 버전",
       "소프트웨어 문자열은 OS·앱 버전을 드러냅니다.",
       "Software 가 없을 때.", "EXIF 칸을 지웁니다."),
    _r("host-computer", "기기", "warn", "HostComputer(컴퓨터 이름)",
       "편집한 컴퓨터 이름은 사용자 이름을 담기도 합니다(예: hong-MacBook).",
       "HostComputer 가 없을 때.", "EXIF 칸을 지웁니다."),
    _r("maker-notes", "기기", "warn", "MakerNote(제조사 전용 칸)",
       "제조사 전용 칸은 표준이 아니라 내용을 다 읽지 못합니다 — 소유자·GPS 가 들어 있을 수 있습니다.",
       "MakerNote 칸이 없을 때.", "EXIF 칸과 함께 지웁니다 — 읽지 못한 채 지웁니다."),
    # ── 시간 ──────────────────────────────────────────────────────────
    _r("taken-at", "시간", "warn", "촬영 시각",
       "촬영 시각은 '언제 어디 있었는지'를 맞추는 데 쓰입니다.",
       "DateTimeOriginal 이 없을 때.", "EXIF 칸을 지웁니다."),
    _r("time-with-offset", "시간", "info", "시간대까지 적힌 촬영 시각",
       "OffsetTime 이 있으면 UTC 로 환산해 다른 기록과 맞출 수 있습니다.",
       "OffsetTime 계열 필드가 없을 때.", "EXIF 칸을 지웁니다."),
    _r("time-mismatch", "시간", "info", "파일 수정 시각과 촬영 시각 차이",
       "수정 시각과 촬영 시각이 크게 다르면, 나중에 편집한 사진입니다.",
       "차이가 30일 이내일 때.", "판정에만 쓰고 지우지 않습니다."),
    _r("gps-time-utc", "시간", "info", "GPS 날짜(UTC)",
       "GPS 날짜는 촬영 날짜와 따로 적혀 있어, 하나를 지워도 다른 쪽에 남습니다.",
       "GPS 날짜가 없을 때.", "GPS IFD 와 함께 지웁니다."),
    # ── 사본 ──────────────────────────────────────────────────────────
    _r("thumbnail-present", "사본", "block", "EXIF 안의 작은 사본(썸네일)",
       "파일 하나에 사진이 두 장 들어 있습니다. 썸네일에도 같은 장면이 담깁니다.",
       "IFD1 썸네일이 없을 때.", "EXIF 칸과 함께 지웁니다."),
    _r("thumbnail-differs", "사본", "block", "썸네일이 본 사진과 다름",
       "자르거나 가린 뒤에도 썸네일은 자르기 전 장면을 보여 줍니다 — '가렸는데 남은' 것과 같습니다.",
       "썸네일이 본 사진과 같은 장면일 때.", "EXIF 칸과 함께 지웁니다."),
    _r("thumbnail-large", "사본", "warn", "썸네일이 큼(32KB 이상)",
       "큰 썸네일은 화면에 띄울 수 있을 만큼 자세합니다 (EXIF 칸 상한이 64KB라 그 아래에서도 큽니다).",
       "썸네일이 32KB 미만일 때.", "EXIF 칸과 함께 지웁니다."),
    _r("png-exif", "사본", "warn", "PNG eXIf 칸",
       "스크린샷 도구·편집 앱이 PNG 에도 EXIF 를 넣습니다.",
       "eXIf 칸이 없을 때.", "eXIf 칸을 지웁니다."),
    # ── 편집 이력 ─────────────────────────────────────────────────────
    _r("edit-history", "편집", "warn", "편집 이력(XMP History·DerivedFrom)",
       "무엇을 언제 어떤 앱으로 고쳤는지가 남습니다 — 원본 파일 이름까지.",
       "이력 필드가 없을 때.", "XMP 패킷을 지웁니다."),
    _r("creator-tool", "편집", "info", "편집 도구 이름",
       "CreatorTool 은 어떤 앱으로 만들었는지를 적습니다.",
       "CreatorTool 이 없을 때.", "XMP 패킷을 지웁니다."),
    _r("xmp-extended", "편집", "warn", "확장 XMP(HasExtendedXMP)",
       "큰 XMP 는 여러 칸에 나뉘어 있습니다 — 첫 칸만 지우면 나머지가 남습니다.",
       "확장 XMP 표시가 없을 때.", "확장 XMP 칸을 모두 지웁니다."),
    _r("xmp-unparsed", "편집", "warn", "XMP 를 끝까지 읽지 못함",
       "깨진 XMP 는 '없다'고 말할 수 없습니다 — 무엇이 들었는지 모릅니다.",
       "XMP 가 정상 파싱됐을 때.", "판정 보류 — 지우면 함께 사라지지만, 읽지는 못합니다."),
    _r("exif-unparsed", "편집", "warn", "EXIF 를 읽지 못함",
       "EXIF 구조가 깨져 내용을 확인할 수 없습니다.",
       "EXIF 가 정상 파싱됐거나 아예 없을 때.", "EXIF 칸을 지웁니다(내용은 못 읽음)."),
    _r("trailing-data", "편집", "warn", "EOI 뒤에 붙은 데이터",
       "사진이 끝난 뒤에 다른 덩어리(AFCP·추가 XMP·앱 데이터)가 붙어 있을 수 있습니다 — 그림만 보면 안 보입니다.",
       "EOI 뒤에 남은 바이트가 없을 때.", "EOI 뒤를 잘라 냅니다."),
    _r("jpeg-comment", "편집", "warn", "JPEG COM(주석) 칸",
       "주석 칸에는 편집 프로그램·사용자가 쓴 글과 원본 경로가 들어갑니다.",
       "COM 칸이 없을 때.", "COM 칸을 지웁니다."),
    _r("app12-ducky", "편집", "info", "APP12(Ducky) 칸",
       "오래된 편집 앱이 남기는 칸입니다.",
       "APP12 칸이 없을 때.", "APP12 칸을 지웁니다."),
    # ── 형식·색 ───────────────────────────────────────────────────────
    _r("orientation-not-normal", "형식", "warn", "회전 표시(Orientation≠1)",
       "EXIF 를 지우면 이 표시도 사라져 사진이 눕습니다 — 픽셀을 돌려 저장해야 합니다.",
       "Orientation 이 1(정상)일 때.", "픽셀을 돌려 저장하고 표시를 지웁니다(재인코딩)."),
    _r("icc-profile", "형식", "info", "ICC 색 프로파일",
       "색을 맞추는 프로파일입니다 — 지우면 색이 바뀔 수 있어 남깁니다.",
       "ICC 프로파일이 없을 때.", "남깁니다(keep).", keep=True),
    _r("adobe-app14", "형식", "info", "Adobe APP14(색 변환 표시)",
       "CMYK·YCCK 색 변환을 알려 주는 칸 — 지우면 색이 뒤집힙니다.",
       "APP14 가 없을 때.", "남깁니다(keep).", keep=True),
    _r("metadata-heavy", "형식", "info", "메타데이터가 파일의 5% 이상",
       "사진보다 설명이 큰 파일은 그만큼 많은 것을 들고 있습니다.",
       "메타데이터가 5% 미만일 때.", "지우면 파일도 작아집니다."),
    _r("png-time", "형식", "info", "PNG tIME 칸",
       "마지막 저장 시각이 남습니다.",
       "tIME 칸이 없을 때.", "tIME 칸을 지웁니다."),
    _r("png-text", "형식", "warn", "PNG 글 칸(tEXt·iTXt·zTXt)",
       "PNG 는 글을 그대로 담습니다 — Author, Comment, XML:com.adobe.xmp 까지.",
       "글 칸이 없을 때.", "글 칸을 지웁니다."),
    _r("webp-metadata", "형식", "warn", "WebP EXIF/XMP 칸",
       "WebP 도 EXIF·XMP 칸을 그대로 담고, VP8X 깃발로 '있다'고 표시합니다.",
       "WebP 가 아니거나 두 칸이 없을 때.", "칸을 지우고 VP8X 깃발을 끕니다."),
    _r("filename-hint", "형식", "info", "파일 이름에 날짜·기기 흔적",
       "IMG_20241121_140233 같은 이름은 지운 메타데이터를 파일 이름에서 다시 말합니다.",
       "이름에 날짜·기기 패턴이 없을 때.", "이름은 사용자가 정합니다 — 이 도구는 바꾸지 않습니다."),
    _r("unsupported-format", "형식", "warn", "읽지 못하는 형식",
       "HEIC/AVIF·TIFF 는 이 도구가 읽지 못합니다 — '깨끗하다'고 말할 수 없습니다.",
       "JPEG·PNG·WebP 일 때.", "판정 보류 — JPEG 로 내보낸 뒤 다시 검사하세요."),
    _r("no-metadata", "형식", "info", "메타데이터 없음",
       "EXIF·XMP·IPTC 어느 것도 없습니다.",
       "메타데이터가 하나라도 있을 때.", "지울 것이 없습니다."),
)

BY_ID = {rule.id: rule for rule in CATALOG}

DATE_RE = re.compile(r"(20\d{2})[:：-](\d{2})[:：-](\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?")
FILENAME_HINT_RE = re.compile(r"(IMG|DSC|PXL|KakaoTalk|Screenshot|스크린샷)[_-]?(20\d{2})?(\d{2})?(\d{2})?", re.I)

SENSITIVE_PNG_KEYS = {"Author", "Artist", "Comment", "Description", "Copyright",
                     "Disclaimer", "Source", "Title", "XML:com.adobe.xmp", "Software"}


def _parse_dt(text: str) -> _dt.datetime | None:
    m = DATE_RE.search(text or "")
    if not m:
        return None
    parts = [int(x) if x else 0 for x in m.groups()]
    try:
        return _dt.datetime(*parts)
    except ValueError:
        return None


def _thumb_differs(photo: Photo) -> tuple[bool, float, str]:
    """썸네일이 본 사진과 같은 장면인지 — 회전은 같은 장면으로 본다.

    비율만 다른 것(작은 원본을 키워 만든 썸네일)은 '다른 장면'이 아니다. 그래서
    내용(32×32 밝기)을 0/90/180/270° 로 견줘 가장 가까운 값을 쓰고, 비율 차이는
    '왜곡'으로 따로 적는다. 자르기처럼 장면이 실제로 달라야 '다른 장면'이다.
    """
    thumb = photo.thumbnail()
    if not thumb:
        return False, 0.0, ""
    try:
        import io

        import numpy as np
        from PIL import Image
    except ImportError:  # pragma: no cover - Pillow 없으면 판정하지 않는다
        return False, 0.0, "Pillow 없음"
    try:
        with Image.open(io.BytesIO(thumb)) as t_img:
            t = t_img.convert("L")
            t_ratio = t.width / t.height if t.height else 0
            t_small = np.asarray(t.resize((32, 32)), dtype=float)
        with Image.open(io.BytesIO(photo.data)) as m_img:
            m = m_img.convert("L")
            m_ratio = m.width / m.height if m.height else 0
            best = 255.0
            for angle in (0, 90, 180, 270):
                rotated = m.rotate(angle, expand=True) if angle else m
                arr = np.asarray(rotated.resize((32, 32)), dtype=float)
                best = min(best, float(np.abs(t_small - arr).mean()))
    except Exception as exc:  # 깨진 썸네일
        return False, 0.0, f"썸네일 해석 실패: {exc}"
    ratio_gap = abs(t_ratio - m_ratio) / m_ratio if m_ratio else 0.0
    differs = best > 18.0 or (ratio_gap > 0.05 and best > 8.0)
    why = f"내용차 {best:.1f} · 비율 {t_ratio:.2f} vs {m_ratio:.2f}"
    return differs, best, why


def evaluate(photo: Photo, options=None) -> list[Finding]:
    findings: list[Finding] = []
    add = lambda rid, where, detail, sample="": findings.append(
        Finding(BY_ID[rid], where, detail, sample))

    exif = photo.exif
    # 위치
    exif_loc = photo.exif_location()
    if exif_loc is not None:
        lat, lon = exif_loc.latitude, exif_loc.longitude
        add("gps-exif", "EXIF GPS", f"{lat:.6f}, {lon:.6f}",
            f"{exif_loc.dms()[0]} {exif_loc.dms()[1]}")
        if exif_loc.altitude is not None and abs(exif_loc.altitude) > 0.5:
            add("gps-altitude", "EXIF GPS", f"고도 {exif_loc.altitude:.1f}m")
        if exif_loc.direction is not None:
            add("gps-direction", "EXIF GPS", f"방향 {exif_loc.direction:.0f}°")
        if exif_loc.date_stamp or exif_loc.time_stamp:
            add("gps-timestamp", "EXIF GPS",
                f"{exif_loc.date_stamp} {exif_loc.time_stamp}".strip())
        sec = exif.get("GPSLatitude")
        den = 0
        if sec is not None and isinstance(sec.value, list) and len(sec.value) >= 3:
            last = sec.value[2]
            den = last[1] if isinstance(last, tuple) else 0
        if den >= 100:
            add("gps-precision", "EXIF GPS", f"초 분모 {den} (약 {0.3 * (100 / den):.2f}m 단위)")
    xmp_gps = photo.xmp_location()
    if xmp_gps is not None and photo.xmp is not None and (
            photo.xmp.gps() or not photo.xmp.parsed):
        add("gps-xmp", "XMP", f"{xmp_gps[0]:.6f}, {xmp_gps[1]:.6f}",
            "" if photo.xmp.parsed else "깨진 XMP 에서 정규식으로 찾음")
    if photo.xmp_ext is not None:
        ext_loc = photo.xmp_ext.gps() or photo.xmp_ext.find_gps_in_raw()
        if ext_loc:
            add("gps-extended-xmp", "XMP 확장", f"{ext_loc[0]:.6f}, {ext_loc[1]:.6f}")
    sources = photo.gps_sources()
    if len(sources) >= 2:
        add("gps-both", "EXIF·XMP", " + ".join(sources))
    if exif is not None and exif.get("GPSProcessingMethod") is not None:
        from .exif import text_of
        method = text_of(exif.get("GPSProcessingMethod"))
        if method:
            add("gps-processing", "EXIF GPS", method)
    if photo.iptc and photo.iptc.sensitive():
        place = [f"{k}={v}" for k, v in photo.iptc.sensitive().items()
                 if k in ("City", "SubLocation", "ProvinceState", "CountryName")]
        if place:
            add("location-iptc", "IPTC", " · ".join(place))
        byline = [f"{k}={v}" for k, v in photo.iptc.sensitive().items()
                  if k in ("By-line", "Credit", "Contact", "CopyrightNotice")]
        if byline:
            add("iptc-byline", "IPTC", " · ".join(byline))
        if photo.iptc.get("CaptionAbstract") or photo.iptc.get("ObjectName") or photo.iptc.get("Headline"):
            add("caption-text", "IPTC", f"{photo.iptc.get('ObjectName') or photo.iptc.get('Headline')} "
                                       f"{photo.iptc.get('CaptionAbstract')}".strip())
        if photo.iptc.keywords:
            add("keywords", "IPTC", ", ".join(photo.iptc.keywords[:6]))
    elif photo.xmp:
        for name in ("City", "Country", "State", "Location", "SubLocation"):
            if photo.xmp.get(name) and "location-iptc" not in {f.rule.id for f in findings}:
                add("location-iptc", "XMP", f"{name}={photo.xmp.get(name)}")
                break

    # 사람
    if exif is not None:
        owner = exif.str("CameraOwnerName")
        if owner:
            add("owner-name", "EXIF", f"CameraOwnerName={owner}")
        artist = [x for x in (exif.str("Artist"), exif.str("Copyright")) if x]
        if artist:
            add("artist-copyright", "EXIF", " · ".join(artist))
        comment = ""
        from .exif import user_comment
        comment = user_comment(exif)
        if comment:
            add("user-comment", "EXIF", comment)
    if photo.xmp is not None:
        owner = photo.xmp.get("OwnerName")
        if owner and not any(f.rule.id == "owner-name" for f in findings):
            add("owner-name", "XMP", f"OwnerName={owner}")
        people = [f"{k}={photo.xmp.get(k)}" for k in ("Creator", "Author", "Rights", "Copyright")
                  if photo.xmp.get(k)]
        if people and not any(f.rule.id == "artist-copyright" for f in findings):
            add("artist-copyright", "XMP", " · ".join(people))
        desc = photo.xmp.get("Description") or photo.xmp.get("Title")
        if desc and not any(f.rule.id == "caption-text" for f in findings):
            add("caption-text", "XMP", desc[:80])

    # 기기
    if exif is not None:
        serials = photo.serials()
        if serials:
            add("serial-number", "EXIF", " · ".join(f"{k}={v}" for k, v in serials.items()))
        if exif.str("ImageUniqueID"):
            add("image-unique-id", "EXIF", exif.str("ImageUniqueID"))
        maker = photo.maker()
        if maker:
            add("device-model", "EXIF", maker)
        if photo.software():
            add("device-software", "EXIF", photo.software())
        if exif.str("HostComputer"):
            add("host-computer", "EXIF", exif.str("HostComputer"))
        if exif.get("MakerNote") is not None:
            size = len(exif.get("MakerNote").raw or b"")
            add("maker-notes", "EXIF", f"{size}B")

    # 시간
    taken = _parse_dt(photo.taken_at())
    if taken:
        add("taken-at", "EXIF", photo.taken_at() + (f" {photo.offset_time()}" if photo.offset_time() else ""))
        if photo.offset_time():
            add("time-with-offset", "EXIF", photo.offset_time())
        if photo.mtime:
            file_dt = _dt.datetime.fromtimestamp(photo.mtime)
            gap = abs((file_dt - taken).days)
            if gap > 30:
                add("time-mismatch", "EXIF", f"촬영 {taken:%Y-%m-%d} vs 파일 {file_dt:%Y-%m-%d} ({gap}일)")
    if exif is not None and exif.str("GPSDateStamp"):
        add("gps-time-utc", "EXIF GPS", exif.str("GPSDateStamp"))

    # 사본
    thumb = photo.thumbnail()
    if thumb:
        add("thumbnail-present", "EXIF IFD1", f"{len(thumb):,}B · {photo.exif.thumbnail_mime if photo.exif else ''}")
        if len(thumb) >= 32_000:
            add("thumbnail-large", "EXIF IFD1", f"{len(thumb):,}B")
        differs, _, why = _thumb_differs(photo)
        if differs:
            add("thumbnail-differs", "EXIF IFD1", f"본 사진과 다른 장면 · {why}")
    if photo.png is not None and photo.png.exif_chunk() is not None:
        add("png-exif", "PNG", f"{len(photo.png.exif_chunk()):,}B")
    if photo.png_text:
        keys = [k for k, _ in photo.png_text]
        add("png-text", "PNG", ", ".join(keys))
        for k, v in photo.png_text:
            if not v or k == "XML:com.adobe.xmp":
                continue
            if k in ("Author", "Artist", "Copyright"):
                if not any(f.rule.id == "artist-copyright" for f in findings):
                    add("artist-copyright", "PNG", f"{k}={v[:60]}")
            elif k in SENSITIVE_PNG_KEYS:
                if not any(f.rule.id == "caption-text" for f in findings):
                    add("caption-text", "PNG", f"{k}={v[:60]}")
        # XMP 가 PNG 안에 들어 있으면 XMP 규칙도 살린다
        if photo.xmp is not None and photo.xmp_ext is None:
            photo.xmp_ext = None

    # 편집
    if photo.xmp is not None:
        if photo.xmp.history_events() or photo.xmp.get("DerivedFrom"):
            add("edit-history", "XMP", " → ".join(photo.xmp.history_events()[:3]) or photo.xmp.get("DerivedFrom"))
        if photo.xmp.get("CreatorTool"):
            add("creator-tool", "XMP", photo.xmp.get("CreatorTool"))
        if photo.xmp.extended_guid or photo.xmp.get("HasExtendedXMP"):
            add("xmp-extended", "XMP", (photo.xmp.extended_guid or "표시 있음")[:20])
        if not photo.xmp.parsed:
            add("xmp-unparsed", "XMP", photo.xmp.error[:70])
    if photo.exif_error:
        add("exif-unparsed", "EXIF", photo.exif_error[:70])
    if photo.jpeg is not None:
        if photo.jpeg.trailing:
            add("trailing-data", "JPEG EOI 뒤", f"{len(photo.jpeg.trailing):,}B",
                photo.jpeg.trailing[:40].decode("latin-1", "replace"))
        com = photo.jpeg.of("COM")
        if com:
            text = com[0].payload.decode("utf-8", "replace").strip()
            add("jpeg-comment", "JPEG COM", text[:80] or f"{len(com[0].payload)}B")
        if photo.jpeg.of("Ducky"):
            add("app12-ducky", "JPEG APP12", f"{len(photo.jpeg.first('Ducky').payload)}B")
        if photo.webp is None and photo.jpeg.of("APP1") and not photo.exif:
            pass

    # 형식·색
    orientation = photo.orientation()
    if orientation != 1:
        add("orientation-not-normal", "EXIF", f"Orientation={orientation}")
    if photo.icc:
        add("icc-profile", "ICC", "남깁니다")
    if photo.adobe:
        add("adobe-app14", "JPEG APP14", "남깁니다")
    meta_bytes = sum(size for name, size in photo.inventory()
                     if name in ("EXIF", "XMP", "XMP-EXT", "IPTC", "COM", "APP12", "ICC", "Ducky")
                     or name.startswith("APP"))
    if photo.size and meta_bytes / photo.size >= 0.05:
        add("metadata-heavy", "칸 합계", f"{meta_bytes:,}B / {photo.size:,}B ({meta_bytes / photo.size * 100:.0f}%)")
    if photo.png is not None:
        if photo.png.of("tIME"):
            add("png-time", "PNG", "tIME")
    if photo.webp is not None and (photo.webp.of("EXIF") or photo.webp.of("XMP ")):
        names = [c.fourcc.strip() for c in photo.webp.chunks if c.fourcc in ("EXIF", "XMP ")]
        add("webp-metadata", "WebP", ", ".join(names))
    if FILENAME_HINT_RE.search(photo.filename()):
        add("filename-hint", "파일 이름", photo.filename())
    if photo.fmt in ("HEIC", "TIFF", "UNKNOWN"):
        add("unsupported-format", photo.fmt, " · ".join(photo.notes)[:90])
    if not findings or all(f.rule.id == "no-metadata" for f in findings):
        pass
    if photo.field_count() == 0 and photo.fmt in ("JPEG", "PNG", "WEBP"):
        add("no-metadata", "파일", "필드 0개")

    order = {"block": 0, "warn": 1, "info": 2}
    findings.sort(key=lambda f: (order[f.rule.severity], f.rule.domain, f.rule.id))
    return findings


def catalog_rows() -> list[dict]:
    return [{
        "id": r.id, "domain": r.domain, "severity": r.severity, "title": r.title,
        "lesson": r.lesson, "fine_when": r.fine_when, "fix": r.fix, "keep": r.keep,
    } for r in CATALOG]
