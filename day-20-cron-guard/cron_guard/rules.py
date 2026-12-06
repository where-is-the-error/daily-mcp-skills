"""규칙 — cron 이 '말한 것'과 '실제로 도는 것' 사이의 차이를 센다.

규칙 하나에 **왜 문제인지 · 어떻게 고치나 · 근거**를 붙였다. 판정만 하고 끝내지 않으려고
`rule_catalog`·`explain_rule` 로 그 자리에서 꺼내 볼 수 있게 했다.

영역: 문법 · 의미 · 시각 · 실행 · 파일 · GitHub · 운영
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import cron as cronmod
from .model import CronFile, Entry, Finding, Rule, Schedule, Workflow

R = Rule

CATALOG: list[Rule] = [
    # ---------------------------------------------------------------- 문법
    R("empty-expression", "빈 표현", "block", "문법",
      "다섯 칸이 없으면 cron 은 이 줄을 읽지 못합니다.",
      "분 시 일 월 요일 다섯 칸을 채웁니다.", "man 5 crontab"),
    R("empty-field", "비어 있는 칸", "block", "문법",
      "다섯 칸 중 하나가 비면 그 줄 전체가 무시됩니다.",
      "`*` 로 채우거나 값을 넣습니다.", "man 5 crontab"),
    R("empty-item", "목록 안의 빈 항목", "warn", "문법",
      "`1,,5` 처럼 쉼표가 겹치면 구현체에 따라 줄 전체를 버립니다.",
      "쉼표 사이를 채우거나 지웁니다.", "man 5 crontab"),
    R("six-fields", "6·7칸 (Quartz)", "block", "문법",
      "cron 은 분·시·일·월·요일 5칸입니다. 6칸은 초를 받는 Quartz 문법이라 cron 은 읽지 못합니다.",
      "맨 앞(초) 칸을 지웁니다. 초 단위가 필요하면 systemd timer·Quartz 를 씁니다.", "man 5 crontab"),
    R("too-few-fields", "칸이 모자람", "block", "문법",
      "다섯 칸보다 적으면 명령인지 값인지 가를 수 없습니다.",
      "빠진 칸을 `*` 로 채웁니다.", "man 5 crontab"),
    R("too-many-fields", "칸이 넘침", "block", "문법",
      "다섯 칸을 넘으면 나머지가 명령으로 밀려 들어가 엉뚱한 명령이 됩니다.",
      "다섯 칸만 남기고 명령을 정리합니다.", "man 5 crontab"),
    R("bad-value", "범위 밖 값·모르는 이름", "block", "문법",
      "분 0~59, 시 0~23, 일 1~31, 월 1~12, 요일 0~7 밖의 값은 그 줄을 무효로 만듭니다.",
      "값을 범위 안으로 고치거나 이름(MON, JAN)을 씁니다.", "man 5 crontab"),
    R("bad-step", "간격이 0 또는 글자", "block", "문법",
      "`*/0` 은 나눌 수 없고 `*/x` 는 숫자가 아닙니다 — cron 은 그 줄을 버립니다.",
      "1 이상의 정수를 씁니다 (`*/5`).", "man 5 crontab"),
    R("reversed-range", "거꾸로 된 범위", "block", "문법",
      "`10-5` 처럼 시작이 끝보다 크면 아무 값도 남지 않습니다.",
      "`5-10` 으로 뒤집습니다.", "man 5 crontab"),
    R("quartz-token", "Quartz 전용 기호", "block", "문법",
      "`?`·`L`·`W`·`#` 는 Quartz 문법입니다. Vixie cron 은 이 기호를 값으로 읽지 못합니다.",
      "cron 에서는 마지막 요일·평일 같은 뜻을 직접 계산해 적습니다.", "man 5 crontab"),
    R("unknown-macro", "모르는 매크로", "block", "문법",
      "`@daily` 같은 매크로는 정해진 것만 됩니다 (@reboot·@yearly·@monthly·@weekly·@daily·@hourly).",
      "정해진 매크로로 바꾸거나 다섯 칸으로 적습니다.", "man 5 crontab"),
    R("bad-line", "읽지 못한 줄", "block", "문법",
      "다섯 칸과 명령으로 나뉘지 않는 줄은 cron 이 조용히 넘깁니다.",
      "값과 명령 사이를 정리하고, 다섯 칸을 채웁니다.", "man 5 crontab"),
    R("missing-command", "명령이 없음", "block", "문법",
      "시각만 있고 명령이 없으면 아무 일도 하지 않습니다.",
      "실행할 명령을 붙입니다.", "man 5 crontab"),
    R("percent-unescaped", "이스케이프 안 한 %", "warn", "문법",
      "cron 에서 첫 `%` 뒤는 **명령이 아니라 표준입력**입니다. `date +%Y` 는 `date +` 만 실행됩니다.",
      "`\\%` 로 이스케이프합니다 (`date +\\%Y`).", "man 5 crontab"),
    R("dow-seven", "요일 7", "info", "문법",
      "요일 `7` 은 일요일이고 `0` 과 같은 값입니다 — 틀린 건 아니지만 헷갈리기 쉽습니다.",
      "`0` 으로 통일하거나 `SUN` 을 씁니다.", "man 5 crontab"),
    R("dow-duplicate", "0과 7을 함께", "info", "문법",
      "`0,7` 은 같은 요일을 두 번 적은 것입니다 (일요일).",
      "하나만 남깁니다.", "man 5 crontab"),
    R("star-slash-one", "*/1", "info", "문법",
      "`*/1` 은 `*` 와 같은 뜻입니다 — 읽는 사람만 헷갈립니다.",
      "`*` 로 줄입니다.", "man 5 crontab"),

    # ---------------------------------------------------------------- 의미
    R("dom-dow-or", "일과 요일은 AND가 아니라 OR", "warn", "의미",
      "일(day-of-month)과 요일(day-of-week)을 **둘 다** 제한하면, cron 은 둘 다 맞는 날이 아니라 "
      "**둘 중 하나만 맞아도** 돕니다. (`0 0 1 * 1` = 매월 1일 또는 매주 월요일)",
      "한쪽만 남기고, 정말 둘 다 필요하면 명령 안에서 날짜를 확인합니다.", "man 5 crontab (Vixie)"),
    R("dom-31", "31일은 다섯 달에 없다", "warn", "의미",
      "31일이 없는 달(2·4·6·9·11월)에는 `31` 이 아무 날과도 맞지 않아 그 달은 통째로 건너뜁니다.",
      "`28-31` 로 두고 명령에서 마지막 날을 확인하거나, 매일 돌리고 조건을 안에서 봅니다.",
      "man 5 crontab"),
    R("dom-30", "30일은 2월에 없다", "info", "의미",
      "2월에는 30일이 없어 그 달만 건너뜁니다.",
      "2월을 빼려는 의도라면 맞습니다. 아니라면 `28-31` 을 씁니다.", "man 5 crontab"),
    R("feb-29", "2월 29일은 4년에 한 번", "warn", "의미",
      "윤년에만 도는 표현입니다. 2100년처럼 100으로 나뉘고 400으로 안 나뉘는 해에는 없습니다.",
      "매년 돌아야 하면 `28` 로 두고 명령에서 확인합니다.", "그레고리력 윤년 규칙"),
    R("never-runs", "영원히 돌지 않음", "block", "의미",
      "앞으로 9년 안에 한 번도 맞는 날이 없습니다 (예: 2월 30일).",
      "날짜·요일을 실제 달력에 있는 값으로 고칩니다.", "그레고리력"),
    R("rare-runs", "1년에 한 번 미만", "warn", "의미",
      "거의 돌지 않는 표현입니다. 의도한 것인지 확인이 필요합니다.",
      "의도가 아니면 요일·일 조건을 풉니다.", "그레고리력"),
    R("every-minute", "매분 실행", "warn", "의미",
      "`* * * * *` 는 하루 1,440번입니다 — 대개는 실수입니다.",
      "필요한 간격으로 줄입니다 (`*/5`).", "man 5 crontab"),

    # ---------------------------------------------------------------- 시각
    R("cron-tz-missing", "시간대를 안 적음", "info", "시각",
      "crontab 은 `CRON_TZ` 가 없으면 서버의 시간대를 씁니다 — 이 파일만 보고는 몇 시인지 알 수 없습니다.",
      "`CRON_TZ=Asia/Seoul` 을 첫 줄에 적습니다.", "man 5 crontab (CRON_TZ)"),
    R("dst-gap", "서머타임에 사라지는 시각", "warn", "시각",
      "서머타임이 시작하는 날 02:30 같은 시각은 존재하지 않아 그날은 건너뜁니다.",
      "서머타임이 없는 시간대(Asia/Seoul)를 쓰거나, 03:00 이후로 옮깁니다.", "zoneinfo"),
    R("dst-fold", "서머타임에 겹치는 시각", "info", "시각",
      "서머타임이 끝나는 날 01:30 은 두 번 있습니다. 구현체에 따라 두 번 돌 수도, 한 번 돌 수도 있습니다.",
      "겹치는 시각을 피합니다.", "zoneinfo"),
    R("midnight", "자정 정각", "info", "시각",
      "00:00 은 날짜가 바뀌는 순간이라 로그·정산의 '어제'가 헷갈리기 쉽습니다.",
      "00:05 처럼 조금 미룹니다.", "운영 경험칙"),
    R("top-of-hour", "정각에 몰림", "info", "시각",
      "분이 0이면 다른 작업·다른 서버와 같은 순간에 몰리기 쉽습니다.",
      "분을 흩습니다 (예: `17 * * * *`).", "cron 부하 경험칙"),
    R("crowd-minute", "같은 분에 여러 작업", "warn", "시각",
      "같은 분에 시작하는 작업이 3개 이상이면 그 순간에 부하가 몰립니다.",
      "분을 나눠 흩습니다.", "운영 경험칙"),

    # ---------------------------------------------------------------- 실행
    R("reboot-job", "@reboot", "info", "실행",
      "`@reboot` 는 주기가 아니라 부팅 때 한 번입니다 — 다시 부팅하지 않으면 다시 돌지 않습니다.",
      "주기 실행이면 다섯 칸으로 적고, 부팅 보충이면 둘 다 둡니다.", "man 5 crontab"),
    R("reboot-only", "@reboot 뿐인 파일", "warn", "실행",
      "이 파일의 모든 작업이 `@reboot` 입니다 — 서버가 오래 켜져 있으면 한 번도 돌지 않습니다.",
      "주기 실행을 하나 이상 둡니다.", "man 5 crontab"),
    R("no-redirect", "출력이 메일로", "info", "실행",
      "cron 은 명령의 출력을 MAILTO 로 보냅니다. 리다이렉트가 없으면 실패 로그가 메일함에 쌓입니다.",
      "`>> /var/log/job.log 2>&1` 로 보내거나 `MAILTO=\"\"` 로 끕니다.", "man 5 crontab"),
    R("relative-script", "상대 경로 스크립트", "warn", "실행",
      "cron 의 기본 PATH 에는 `.` 이 없어 `backup.sh` 는 '없는 명령'이 됩니다.",
      "절대 경로(`/home/me/bin/backup.sh`)로 적습니다.", "man 5 crontab (PATH)"),
    R("secret-in-command", "명령줄에 비밀", "block", "실행",
      "crontab 은 `crontab -l` 과 `/etc/cron.d` 로 다른 사용자에게도 보입니다 — 토큰이 그대로 노출됩니다.",
      "환경변수 파일(권한 600)에서 읽게 합니다.", "crontab 파일 권한"),
    R("secret-in-env", "환경변수 줄에 비밀", "warn", "실행",
      "crontab 의 환경변수도 파일에 그대로 남습니다.",
      "비밀은 600 권한의 별도 파일에서 읽습니다.", "crontab 파일 권한"),
    R("no-lock", "잠금 없이 겹침", "warn", "실행",
      "실행 시간이 주기보다 길면 앞 실행이 끝나기 전에 다음이 시작됩니다 — 동시에 여러 개가 돕니다.",
      "`flock -n /tmp/job.lock 명령` 으로 겹침을 막습니다.", "flock(1)"),
    R("duration-over-interval", "실행 시간 ≥ 주기", "warn", "실행",
      "주석으로 적은 실행 시간이 주기보다 길거나 같습니다 — 매번 겹칩니다.",
      "주기를 늘리거나 잠금을 겁니다.", "flock(1)"),
    R("sudo-in-cron", "sudo 로 실행", "warn", "실행",
      "cron 에서 sudo 는 tty 가 없어 실패하거나 암호를 기다리다 멈춥니다.",
      "필요한 권한의 사용자 crontab 으로 옮깁니다.", "sudo(8)"),
    R("no-path-set", "PATH 를 안 정함", "info", "실행",
      "cron 의 기본 PATH 는 `/usr/bin:/bin` 정도라, 셸에서 되던 명령이 안 될 수 있습니다.",
      "`PATH=/usr/local/bin:/usr/bin:/bin` 을 파일 위에 적습니다.", "man 5 crontab"),

    # ---------------------------------------------------------------- 파일
    R("hash-midline", "명령 뒤 # 주석", "warn", "파일",
      "crontab 에서 `#` 은 **줄 맨 앞**에서만 주석입니다. 명령 뒤의 `# ...` 는 명령의 일부로 넘어갑니다.",
      "주석이 필요하면 줄을 따로 씁니다.", "man 5 crontab"),
    R("duplicate-entry", "같은 줄이 두 번", "warn", "파일",
      "같은 표현·같은 명령이 두 번이면 그 순간에 두 번 실행됩니다.",
      "하나를 지웁니다.", "crontab"),
    R("many-entries", "한 파일에 너무 많음", "info", "파일",
      "한 파일에 20개를 넘으면 소유자·로그·겹침을 관리하기 어려워집니다.",
      "주제별 파일(/etc/cron.d/*)로 나눕니다.", "운영 경험칙"),
    R("empty-file", "작업이 없음", "warn", "파일",
      "읽은 작업이 0개입니다 — 파일이 비었거나 형식이 전부 틀렸습니다.",
      "줄을 확인합니다.", "crontab"),
    R("crlf", "CRLF 줄바꿈", "info", "파일",
      "윈도우에서 저장한 파일은 `\\r` 이 명령 끝에 붙어 '그런 파일 없음'이 됩니다.",
      "LF 로 저장합니다.", "crontab"),
    R("commented-schedule", "주석 처리된 일정", "info", "파일",
      "`# 0 3 * * * ...` 처럼 주석 안에 일정이 있습니다 — 꺼 둔 작업인지 확인이 필요합니다.",
      "다시 켤 것이면 주석을 풀고, 아니면 지웁니다.", "crontab"),
    R("wrong-user-field", "사용자 칸이 이상함", "block", "파일",
      "시스템 crontab 의 사용자 칸에 경로가 들어가면 그 줄은 실행되지 않습니다.",
      "사용자 이름만 적습니다 (`root`).", "man 5 crontab"),
    R("env-space", "= 주변 공백", "info", "파일",
      "`VAR = value` 는 구현체에 따라 환경변수가 아니라 명령으로 읽힙니다.",
      "`VAR=value` 로 붙여 씁니다.", "man 5 crontab"),

    # ---------------------------------------------------------------- GitHub
    R("gha-under-5min", "5분보다 짧은 간격", "block", "GitHub",
      "GitHub Actions 의 schedule 은 가장 짧아도 5분입니다. 그보다 짧으면 아예 예약되지 않습니다.",
      "`*/5` 이상으로 줄입니다.", "GitHub Docs — schedule"),
    R("gha-utc", "UTC 표기", "info", "GitHub",
      "워크플로의 cron 은 UTC 입니다 — 현지 시각과 9시간 차이(한국)가 납니다.",
      "현지 시각 −9시간으로 적고 주석에 현지 시각을 남깁니다.", "GitHub Docs — schedule"),
    R("gha-no-concurrency", "concurrency 없음", "info", "GitHub",
      "schedule 은 지연될 수 있어 앞 실행과 겹칠 수 있습니다. concurrency 가 없으면 둘이 같이 돕니다.",
      "`concurrency: {group: nightly, cancel-in-progress: false}` 를 둡니다.", "GitHub Docs — concurrency"),
    R("gha-60-days", "60일 뒤 꺼짐", "info", "GitHub",
      "저장소에 60일 동안 활동이 없으면 schedule 워크플로가 자동으로 꺼집니다.",
      "필요하면 다시 켜고, 오래 도는 자동화는 별도 스케줄러를 씁니다.", "GitHub Docs — schedule"),
    R("gha-many-schedules", "한 워크플로에 여러 schedule", "info", "GitHub",
      "schedule 이 여럿이면 각각 독립 실행되고, 로그에서 어느 것이 돌았는지 구분하기 어렵습니다.",
      "워크플로를 나누거나 `github.event.schedule` 로 분기합니다.", "GitHub Docs — schedule"),
    R("gha-timeout", "timeout 을 안 정함", "info", "GitHub",
      "job 의 기본 timeout 은 360분입니다 — 멈춘 실행이 6시간을 잡고 있을 수 있습니다.",
      "`timeout-minutes` 를 작업에 맞게 적습니다.", "GitHub Docs — jobs.<id>.timeout-minutes"),
    R("gha-no-schedule", "schedule 이벤트 없음", "info", "GitHub",
      "이 파일에는 `on.schedule` 이 없습니다 — cron 을 읽을 것이 없습니다.",
      "schedule 을 추가하거나 다른 파일을 엽니다.", "GitHub Docs — schedule"),
    R("schedule-shape", "schedule 모양이 틀림", "block", "GitHub",
      "`on.schedule` 은 `- cron: '...'` 목록이어야 합니다.",
      "목록 모양으로 고칩니다.", "GitHub Docs — schedule"),

    # ---------------------------------------------------------------- 운영
    R("no-duration", "실행 시간을 모름", "info", "실행",
      "`# duration: 45m` 이 없으면 겹침을 계산할 수 없습니다 — 같은 분에 시작하는 것만 셉니다.",
      "명령 위 줄에 `# duration: 45m` 을 적습니다.", "이 도구의 규약"),
    R("yaml-error", "YAML 을 읽지 못함", "block", "GitHub",
      "YAML 문법이 틀리면 GitHub 도 워크플로를 읽지 못합니다.",
      "문법을 고칩니다.", "YAML"),
]

BY_ID = {rule.id: rule for rule in CATALOG}
ISSUE_RULE = {
    "empty-expression": "empty-expression", "empty-field": "empty-field", "empty-item": "empty-item",
    "six-fields": "six-fields", "too-few-fields": "too-few-fields",
    "too-many-fields": "too-many-fields", "bad-value": "bad-value", "bad-step": "bad-step",
    "reversed-range": "reversed-range", "quartz-token": "quartz-token",
    "unknown-macro": "unknown-macro", "macro-args": "macro-args", "bad-line": "bad-line",
    "missing-command": "missing-command", "percent-unescaped": "percent-unescaped",
    "crlf": "crlf", "env-space": "env-space",
    "yaml-error": "yaml-error", "yaml-shape": "yaml-error", "schedule-shape": "schedule-shape",
    "schedule-item": "schedule-shape", "no-schedule": "gha-no-schedule",
    "empty-schedule": "gha-no-schedule",
}

SECRET_PATTERNS = (
    "ghp_", "gho_", "github_pat_", "sk-", "xoxb-", "xoxp-", "AKIA", "AIza", "glpat-",
    "-----BEGIN", "password=", "passwd=", "token=", "api_key=", "apikey=", "secret=",
)


def _finding(rule_id: str, where: str, detail: str, line: int = 0, entry: str = "") -> Finding:
    return Finding(rule=BY_ID[rule_id], where=where, detail=detail, line=line, entry=entry)


def has_secret(text: str) -> str:
    lowered = text.lower()
    for pattern in SECRET_PATTERNS:
        if pattern.lower() in lowered:
            return pattern
    if "@" in text and "://" in text and ":" in text.split("://", 1)[1].split("@")[0]:
        return "URL 자격 증명"
    return ""


def _year_count(schedule: Schedule, tz: str, year: int = 2027) -> int:
    return cronmod.year_run_count(schedule, year, tz)


def _dst_zone(tz: str) -> bool:
    return cronmod.has_dst(tz)


def _dst_issues(schedule: Schedule, tz: str) -> tuple[bool, bool]:
    gap = fold = False
    for year in (2027, 2028):
        day = date(year, 1, 1)
        while day.year == year:
            if not cronmod.day_matches(schedule, day):
                day += timedelta(days=1)
                continue
            zone = ZoneInfo(tz)
            for hour, minute in cronmod.times_of_day(schedule):
                naive = datetime(day.year, day.month, day.day, hour, minute)
                if not cronmod._exists_local(naive, zone):
                    gap = True
                elif cronmod._is_fold(naive, zone):
                    fold = True
            day += timedelta(days=1)
    return gap, fold


def expression_findings(schedule: Schedule, where: str, line: int = 0, tz: str = "",
                        check_dst: bool = True) -> list[Finding]:
    out: list[Finding] = []
    for issue in schedule.issues:
        rule_id = ISSUE_RULE.get(issue.kind)
        if rule_id:
            out.append(_finding(rule_id, where, issue.message, issue.line or line, schedule.raw))
    if not schedule.ok or schedule.special:
        if schedule.special == "@reboot":
            out.append(_finding("reboot-job", where, "@reboot — 부팅 때 한 번", line, schedule.raw))
        return out

    zone = tz or schedule.tz or "UTC"
    if schedule.or_days:
        total = _year_count(schedule, zone)
        from . import cron as _cron
        dom_only = Schedule(raw="", minute=schedule.minute, hour=schedule.hour, dom=schedule.dom,
                            month=schedule.month, dow=_cron.parse_field("*", _cron.DOW)[0], tz=schedule.tz)
        dow_only = Schedule(raw="", minute=schedule.minute, hour=schedule.hour,
                            dom=_cron.parse_field("*", _cron.DOM)[0], month=schedule.month,
                            dow=schedule.dow, tz=schedule.tz)
        out.append(_finding("dom-dow-or", where,
                            f"일 조건만 보면 1년 {_year_count(dom_only, zone)}회, 요일 조건만 보면 "
                            f"{_year_count(dow_only, zone)}회인데, 지금은 OR 라 1년 {total}회 돕니다",
                            line, schedule.raw))
    dom = schedule.dom
    if dom is not None and not dom.star:
        if 31 in dom.values:
            out.append(_finding("dom-31", where, "31일이 없는 2·4·6·9·11월은 통째로 건너뜁니다",
                                line, schedule.raw))
        if 30 in dom.values:
            out.append(_finding("dom-30", where, "2월에는 30일이 없어 그 달만 건너뜁니다", line, schedule.raw))
        if schedule.month is not None and schedule.month.values == {2} and dom.values == {29}:
            out.append(_finding("feb-29", where, "2월 29일 — 4년에 한 번, 2100년에는 없습니다",
                                line, schedule.raw))
    if cronmod.times_of_day(schedule) and schedule.minute and schedule.minute.is_full \
            and schedule.hour is not None and schedule.hour.is_full and schedule.dom.star \
            and schedule.dow.star and schedule.month.is_full:
        out.append(_finding("every-minute", where, "하루 1,440번 실행됩니다", line, schedule.raw))
    if schedule.minute is not None and schedule.minute.values == {0} and schedule.hour is not None \
            and schedule.hour.is_full:
        out.append(_finding("top-of-hour", where, "매시 정각 — 다른 작업과 같은 순간에 몰립니다",
                            line, schedule.raw))
    if schedule.minute is not None and schedule.minute.values == {0} and schedule.hour is not None \
            and schedule.hour.values == {0} and schedule.dom.star and schedule.dow.star:
        out.append(_finding("midnight", where, "00:00 — 날짜가 바뀌는 순간", line, schedule.raw))
    if "*/1" in schedule.raw:
        out.append(_finding("star-slash-one", where, "`*/1` 은 `*` 와 같습니다", line, schedule.raw))
    dow = schedule.dow
    if dow is not None and not dow.star:
        if "7" in dow.raw.replace(" ", "").split(",") or any(
                part.strip().startswith("7") or part.strip().endswith("7") for part in dow.raw.split(",")):
            out.append(_finding("dow-seven", where, "요일 7 = 일요일", line, schedule.raw))
        values = [part.strip() for part in dow.raw.split(",")]
        if "0" in values and "7" in values:
            out.append(_finding("dow-duplicate", where, "0,7 은 같은 요일(일요일)", line, schedule.raw))

    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    found = cronmod.next_runs(schedule, start, 1, zone, horizon_days=366 * 9)
    if not found:
        out.append(_finding("never-runs", where, "앞으로 9년 안에 맞는 날이 없습니다", line, schedule.raw))
    else:
        a_year = _year_count(schedule, zone)
        if a_year == 0 and found[0].year > start.year:
            out.append(_finding("rare-runs", where,
                                f"다음 실행이 {found[0].year}년 — 1년에 한 번 미만입니다", line, schedule.raw))
        elif a_year == 1 and found[0].year > start.year:
            out.append(_finding("rare-runs", where, "1년에 1회 미만", line, schedule.raw))
    if check_dst and tz and _dst_zone(tz):
        gap, fold = _dst_issues(schedule, tz)
        if gap:
            out.append(_finding("dst-gap", where, f"{tz} 에서 서머타임 시작 때 사라지는 시각이 있습니다",
                                line, schedule.raw))
        if fold:
            out.append(_finding("dst-fold", where, f"{tz} 에서 서머타임 종료 때 겹치는 시각이 있습니다",
                                line, schedule.raw))
    return out


def _command_findings(entry: Entry, where: str, mailto_set: bool) -> list[Finding]:
    out: list[Finding] = []
    command = entry.command.strip()
    line = entry.line
    if not command:
        return out
    secret = has_secret(command)
    if secret:
        out.append(_finding("secret-in-command", where,
                            f"명령에 `{secret}` 모양의 값이 그대로 있습니다 (값은 출력하지 않습니다)",
                            line, entry.label))
    first = command.split()[0]
    if first == "sudo":
        out.append(_finding("sudo-in-cron", where, "sudo 로 시작합니다", line, entry.label))
    if first.endswith((".sh", ".py", ".rb", ".pl")) and "/" not in first:
        out.append(_finding("relative-script", where,
                            f"`{first}` — PATH 에 `.` 이 없어 찾지 못합니다", line, entry.label))
    if ">" not in command and mailto_set:
        pass  # 파일 단위로 한 번만 센다 (check_crontab)
    if " #" in command:
        out.append(_finding("hash-midline", where, "명령 뒤의 `#` 은 주석이 아닙니다", line, entry.label))
    if entry.duration_min is not None:
        runs = cronmod.next_runs(entry.schedule, datetime(2026, 1, 1, tzinfo=timezone.utc), 2,
                                 entry.timezone())
        if len(runs) == 2:
            gap = (runs[1] - runs[0]).total_seconds() / 60
            if entry.duration_min >= gap:
                out.append(_finding("duration-over-interval", where,
                                    f"실행 {entry.duration_min:g}분 ≥ 주기 {gap:g}분", line, entry.label))
    return out


def _reboot_only(cronfile: CronFile, where: str) -> list[Finding]:
    if cronfile.entries and not cronfile.scheduled():
        return [_finding("reboot-only", where, f"작업 {len(cronfile.entries)}개가 전부 @reboot", 0, "")]
    return []


def _file_findings(cronfile: CronFile, where: str) -> list[Finding]:
    out: list[Finding] = []
    if not cronfile.entries and not cronfile.issues:
        out.append(_finding("empty-file", where, "읽은 작업이 없습니다", 0, ""))
    if cronfile.entries and len(cronfile.entries) > 20:
        out.append(_finding("many-entries", where, f"작업 {len(cronfile.entries)}개", 0, ""))
    seen: dict[tuple[str, str], int] = {}
    for entry in cronfile.entries:
        key = (entry.schedule.normalized(), entry.command)
        if key in seen:
            out.append(_finding("duplicate-entry", where,
                                f"줄 {seen[key]} 와 같은 줄입니다", entry.line, entry.label))
        else:
            seen[key] = entry.line
    if cronfile.kind == "system":
        for entry in cronfile.entries:
            if "/" in entry.user or not entry.user:
                out.append(_finding("wrong-user-field", where,
                                    f"사용자 칸 `{entry.user}`", entry.line, entry.label))
    for number, comment in cronfile.comments:
        text = comment.lstrip("#").strip()
        if not text:
            continue
        parsed = cronmod.parse_expression(" ".join(text.split()[:5]))
        if parsed.ok and not parsed.special:
            out.append(_finding("commented-schedule", where,
                                f"주석 안의 일정 — `{text[:40]}`", number, ""))
    if not any(name == "PATH" for name in cronfile.env):
        pass
    return out


def check_crontab(cronfile: CronFile, tz: str | None = None) -> list[Finding]:
    where = cronfile.name
    zone = tz or cronfile.tz or "Asia/Seoul"
    out: list[Finding] = []
    for issue in cronfile.issues:
        rule_id = ISSUE_RULE.get(issue.kind)
        if rule_id:
            out.append(_finding(rule_id, where, issue.message, issue.line, issue.token))
    mailto_set = cronfile.env.get("MAILTO", "x") != ""
    missing_duration = 0
    no_redirect = 0
    for entry in cronfile.entries:
        out.extend(expression_findings(entry.schedule, where, entry.line, zone,
                                       check_dst=not entry.schedule.special))
        out.extend(_command_findings(entry, where, mailto_set))
        if entry.command and ">" not in entry.command and mailto_set and not entry.schedule.special:
            no_redirect += 1
        if entry.duration_min is None and not entry.schedule.special and entry.schedule.ok:
            missing_duration += 1
    if missing_duration:
        out.append(_finding("no-duration", where,
                            f"실행 시간을 모르는 작업 {missing_duration}개 — 겹침은 같은 분만 셉니다",
                            0, ""))
    if no_redirect:
        out.append(_finding("no-redirect", where, f"출력 리다이렉트가 없는 작업 {no_redirect}개",
                            0, ""))
    if "CRON_TZ" not in cronfile.env and tz is None:
        out.append(_finding("cron-tz-missing", where,
                            f"`CRON_TZ` 가 없습니다 — 서버 시간대({zone})를 그대로 씁니다", 0, ""))
    if not any(name == "PATH" for name in cronfile.env) and cronfile.entries:
        out.append(_finding("no-path-set", where,
                            "PATH 를 안 정했습니다 — 기본값은 `/usr/bin:/bin` 정도입니다", 0, ""))
    for name, value in cronfile.env.items():
        secret = has_secret(value)
        if secret:
            out.append(_finding("secret-in-env", where,
                                f"`{name}` 값이 `{secret}` 모양입니다", 0, name))
    out.extend(_file_findings(cronfile, where))
    out.extend(_reboot_only(cronfile, where))

    unique: list[Finding] = []
    seen: set[tuple[str, int, str]] = set()
    for item in out:
        key = (item.rule.id, item.line, item.detail)
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique


def _interval_minutes(expression: str) -> float | None:
    schedule = cronmod.parse_expression(expression, tz="UTC")
    if not schedule.ok:
        return None
    runs = cronmod.next_runs(schedule, datetime(2026, 1, 1, tzinfo=timezone.utc), 2, "UTC")
    if len(runs) < 2:
        return None
    return (runs[1] - runs[0]).total_seconds() / 60


def check_workflow(workflow: Workflow, local_tz: str = "Asia/Seoul") -> list[Finding]:
    where = workflow.filename
    out: list[Finding] = []
    for issue in workflow.issues:
        rule_id = ISSUE_RULE.get(issue.kind)
        if rule_id:
            out.append(_finding(rule_id, where, issue.message, issue.line, issue.token))
    for item in workflow.crons:
        schedule = cronmod.parse_expression(item.expression, tz="UTC")
        out.extend(expression_findings(schedule, where, item.line, "UTC", check_dst=False))
        interval = _interval_minutes(item.expression)
        if interval is not None and interval < 5:
            out.append(_finding("gha-under-5min", where,
                                f"간격 {interval:g}분 — GitHub 은 5분보다 짧으면 예약하지 않습니다",
                                item.line, item.expression))
        if local_tz and local_tz != "UTC" and schedule.ok and schedule.special == "":
            local = cronmod.local_time_of(item.expression, local_tz)
            out.append(_finding("gha-utc", where,
                                f"UTC `{item.expression}` = {local_tz} {local}", item.line, item.expression))
    if workflow.crons and not workflow.has_concurrency:
        out.append(_finding("gha-no-concurrency", where, "워크플로에 `concurrency` 가 없습니다", 0, ""))
    if workflow.crons:
        out.append(_finding("gha-60-days", where,
                            "저장소에 60일 활동이 없으면 schedule 이 꺼집니다", 0, ""))
    if len(workflow.crons) > 1:
        out.append(_finding("gha-many-schedules", where,
                            f"한 워크플로에 schedule {len(workflow.crons)}개", 0, ""))
    if workflow.crons and workflow.jobs_without_timeout:
        out.append(_finding("gha-timeout", where,
                            f"`timeout-minutes` 가 없는 job {workflow.jobs_without_timeout}개 "
                            f"(기본 360분)", 0, ""))
    return out


def catalog(area: str = "") -> list[Rule]:
    if not area:
        return list(CATALOG)
    return [rule for rule in CATALOG if rule.area == area]


def areas() -> list[str]:
    out: list[str] = []
    for rule in CATALOG:
        if rule.area not in out:
            out.append(rule.area)
    return out
