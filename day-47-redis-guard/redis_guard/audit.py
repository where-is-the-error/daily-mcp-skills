"""채점 — 설정 한 벌을 읽어 규칙 132종으로 재고 점수·판정을 낸다.

점수 = 100 − 25×막음 − 8×주의 (0 아래로는 내려가지 않는다).
막음이나 확인(hold)이 하나라도 있으면 보류(hold), 주의만 있으면 주의(warn), 아니면 통과(pass).
"""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass, field
from pathlib import Path

from .acl import (COMMON_HASHES, COMMON_PASSWORDS, AclUser, Selector, allowed_entries,
                  glob_match, rule_allows)
from .bundle import Bundle, load_bundle
from .commands import CommandDB, load_db
from .conf import (Directive, SPECS, bind_addresses, effective_config, parse_memory,
                   parse_octal)
from .rule_defs import (AREA_LABEL, AREA_ORDER, RULE_MAP, SCORE_PENALTY, SEVERITY_ORDER,
                        get_rule)


@dataclass
class Finding:
    rule: str
    area: str
    severity: str
    title: str
    message: str
    file: str = ""
    line: int = 0
    subject: str = ""

    def as_dict(self) -> dict:
        return {"rule": self.rule, "area": self.area, "severity": self.severity,
                "title": self.title, "message": self.message, "file": self.file,
                "line": self.line, "subject": self.subject}


@dataclass
class AuditResult:
    score: int
    verdict: str
    counts: dict[str, int]
    findings: list[Finding]
    area_counts: dict[str, int]
    rule_count: int
    stats: dict
    label: str = ""
    bundle: Bundle | None = None
    effective: dict[str, str] = field(default_factory=dict)

    def summary_line(self) -> str:
        c = self.counts
        verdict_ko = {"pass": "통과", "warn": "주의", "hold": "보류"}[self.verdict]
        return (f"점수 {self.score}/100 · 판정 {verdict_ko} (막음 {c['block']} · 주의 {c['warn']} · "
                f"참고 {c['note']} · 확인 {c['hold']})")

    def to_dict(self) -> dict:
        return {"score": self.score, "verdict": self.verdict, "counts": self.counts,
                "area_counts": self.area_counts, "rule_count": self.rule_count,
                "stats": self.stats,
                "findings": [f.as_dict() for f in self.findings]}

    def by_rule(self, rule_id: str) -> list[Finding]:
        return [f for f in self.findings if f.rule == rule_id]


def summarize(findings: list[Finding]) -> dict:
    counts = {s: 0 for s in SEVERITY_ORDER}
    areas = {a: 0 for a in AREA_ORDER}
    for f in findings:
        counts[f.severity] = counts.get(f.severity, 0) + 1
        areas[f.area] = areas.get(f.area, 0) + 1
    score = max(0, 100 - SCORE_PENALTY["block"] * counts["block"] - SCORE_PENALTY["warn"] * counts["warn"])
    if counts["block"] or counts["hold"]:
        verdict = "hold"
    elif counts["warn"]:
        verdict = "warn"
    else:
        verdict = "pass"
    return {"score": score, "verdict": verdict, "counts": counts, "area_counts": areas}


def _sorted(findings: list[Finding]) -> list[Finding]:
    sev_rank = {s: i for i, s in enumerate(SEVERITY_ORDER)}
    area_rank = {a: i for i, a in enumerate(AREA_ORDER)}
    return sorted(findings, key=lambda f: (sev_rank.get(f.severity, 9), area_rank.get(f.area, 9),
                                           f.file, f.line, f.rule, f.subject))


class _Linter:
    def __init__(self, bundle: Bundle, db: CommandDB):
        self.b = bundle
        self.db = db
        self.conf = bundle.conf
        self.acl = bundle.acl
        self.eff = effective_config(self.conf, db) if self.conf is not None else {}
        self.findings: list[Finding] = []
        self.users = bundle.users
        self.default = self.users.get("default")
        self.is_acl = self.acl is not None
        self.bind = bind_addresses(self.eff) if self.conf is not None else {
            "explicit": False, "active": [], "wildcard_v4": False, "wildcard_v6": False,
            "loopback_only": False, "public": []}
        if self.conf is not None:
            self.bind["explicit"] = self.conf.last("bind") is not None

    # ------------------------------------------------------------------ 도구
    def add(self, rule_id: str, message: str, file: str = "", line: int = 0, subject: str = ""):
        r = get_rule(rule_id)
        if r is None:
            raise KeyError(f"모르는 규칙 {rule_id}")
        self.findings.append(Finding(rule_id, r.area, r.severity, r.title, message,
                                     file or self.b.label, line, subject))

    def d(self, name: str) -> Directive | None:
        return self.conf.last(name) if self.conf is not None else None

    def val(self, name: str, default: str = "") -> str:
        return self.eff.get(name, default)

    def boolv(self, name: str, default: bool = False) -> bool:
        v = self.val(name)
        return v == "yes" if v else default

    def intv(self, name: str, default: int = 0) -> int:
        try:
            return int(self.val(name))
        except (TypeError, ValueError):
            return default

    # ------------------------------------------------------------------ 실행
    def run(self) -> list[Finding]:
        self.emit_bundle_issues()
        if self.conf is None and self.acl is None:
            return _sorted(self.findings)
        if not self.db.commands:
            self.add("file-dataset-missing", "명령·파라미터 표(commands.tsv.gz · params.tsv.gz)를 읽지 못해 모르는 지시어·명령은 확인으로 남긴다")
        if self.acl is None and self.b.acl_unresolved:
            d = self.b.aclfile_directive
            self.add("file-aclfile-unresolved",
                     f"aclfile '{d.args[1] if d and len(d.args) > 1 else ''}' 파일을 함께 넘기지 않았다 — 사용자 권한은 판정하지 않는다",
                     d.file if d else "", d.line if d else 0)
        if self.conf is not None:
            self.config_checks()
        if self.acl is not None:
            self.aclfile_checks()
        self.user_checks()
        return _sorted(self.findings)

    def emit_bundle_issues(self):
        for issue in self.b.issues:
            r = get_rule(issue.rule)
            if r is None:
                continue
            self.findings.append(Finding(issue.rule, r.area, r.severity, r.title,
                                         issue.detail or r.title, issue.file or self.b.label,
                                         issue.line, issue.subject))

    # ------------------------------------------------------------------ 설정 파일
    def config_checks(self):
        conf = self.conf
        for inc in conf.includes:
            if not inc.get("resolved"):
                self.add("file-include-unresolved",
                         f"include '{inc.get('arg', '')}' 파일을 함께 읽지 못했다 — 그 안의 설정은 판정 밖이다",
                         inc.get("file", ""), inc.get("line", 0), inc.get("arg", ""))
        # 중복 지시어 (한 값만 쓰는 것)
        seen: dict[str, list[Directive]] = {}
        for d in conf.directives:
            if d.name in SPECS and d.name not in ("save", "loadmodule", "rename-command", "user"):
                seen.setdefault(d.name, []).append(d)
        for name, items in seen.items():
            if len(items) > 1:
                lines = ", ".join(str(x.line) for x in items)
                self.add("file-duplicate-directive",
                         f"'{name}' 이 {len(items)}번 나온다 (줄 {lines}) — Redis 는 마지막 값(줄 {items[-1].line})만 쓴다",
                         items[-1].file, items[-1].line, name)

        # ---- 네트워크
        bd = self.d("bind")
        if bd is None:
            self.add("net-bind-missing", "bind 가 없다 — Redis 기본값은 모든 주소('* -::*')다", conf.files[0] if conf.files else "")
        else:
            if self.bind["wildcard_v4"]:
                self.add("net-bind-wildcard", f"bind 에 모든 IPv4 주소 — {' '.join(bd.args[1:])}", bd.file, bd.line, "bind")
            if self.bind["wildcard_v6"]:
                self.add("net-bind-wildcard-v6", f"bind 에 모든 IPv6 주소 — {' '.join(bd.args[1:])}", bd.file, bd.line, "bind")
            if self.bind["public"]:
                self.add("net-bind-public", f"루프백 아닌 주소에 직접 연다 — {', '.join(self.bind['public'])}", bd.file, bd.line, "bind")
        pm = self.d("protected-mode")
        if pm is not None and not self.boolv("protected-mode", True):
            self.add("net-protected-mode-no", "protected-mode no — 비밀번호 없는 원격 연결을 막던 안전장치가 꺼졌다", pm.file, pm.line, "protected-mode")

        port = self.intv("port", 6379)
        tls_port = self.intv("tls-port", 0)
        usock = self.d("unixsocket")
        if self.d("port") is not None and port == 0:
            if tls_port == 0 and usock is None:
                pd = self.d("port")
                self.add("net-no-listener", "port 0 이고 tls-port·unixsocket 도 없다 — Redis 가 아무 연결도 받지 않는다", pd.file, pd.line, "port")
            else:
                pd = self.d("port")
                self.add("net-port-zero", "port 0 — tls-port 나 unixsocket 이 연결을 받는다", pd.file, pd.line, "port")
        if usock is not None:
            perm = self.d("unixsocketperm")
            if perm is None:
                self.add("net-unixsocket-perm-missing", f"unixsocket '{usock.args[1] if len(usock.args) > 1 else ''}' 에 unixsocketperm 이 없다 — 프로세스 umask 를 따라간다", usock.file, usock.line, "unixsocket")
            else:
                mode = parse_octal(perm.args[1]) if len(perm.args) > 1 else None
                if mode is not None and mode & 0o007:
                    self.add("net-unixsocket-world", f"unixsocketperm {perm.args[1]} — 다른 사용자 비트가 켜져 있다", perm.file, perm.line, "unixsocketperm")
                elif mode is not None and mode & 0o070:
                    self.add("net-unixsocket-group", f"unixsocketperm {perm.args[1]} — 같은 그룹이 접속할 수 있다", perm.file, perm.line, "unixsocketperm")
            path = usock.args[1] if len(usock.args) > 1 else ""
            for prefix in ("/tmp/", "/var/tmp/", "/dev/shm/"):
                if path.startswith(prefix):
                    self.add("net-unixsocket-tmp", f"unixsocket '{path}' 이 공용 임시 디렉터리에 있다 — 심볼릭 링크·선점에 노출된다", usock.file, usock.line, "unixsocket")
                    break

        # ---- 인증 · 열림
        self.auth_checks()

        # ---- 위험 명령·설정
        self.danger_checks()

        # ---- 영속화 · 복제 · TLS · 클러스터 · 운영
        self.persist_checks()
        self.repl_checks()
        self.tls_checks()
        self.cluster_checks()
        self.hygiene_checks()

    def auth_checks(self):
        d = self.default
        default_on_nopass = bool(d and d.enabled and d.nopass and not d.errors)
        explicit_remote = self.bind["explicit"] and (self.bind["wildcard_v4"] or self.bind["wildcard_v6"] or bool(self.bind["public"]))
        protected = self.boolv("protected-mode", True)
        if default_on_nopass:
            if explicit_remote or (not self.bind["explicit"] and not protected):
                where = "bind 가 원격 주소를 포함한다" if explicit_remote else "protected-mode no 이고 bind 도 없다"
                self.add("auth-open-remote", f"default 사용자가 on+nopass 인데 {where} — 비밀번호 없이 네트워크에서 누구나 붙는다",
                         d.source or self.b.label, d.line, "default")
            elif not self.bind["explicit"] and protected:
                self.add("auth-open-protected-only", "default 사용자가 on+nopass · bind 없음 — protected-mode yes 가 비루프백을 막고 있을 뿐이다",
                         d.source or self.b.label, d.line, "default")

        # 로그인할 수 있는 사용자가 하나도 없나
        if d is not None and not d.enabled:
            logins = [u for u in self.users.values() if u.enabled and (u.nopass or u.passwords)]
            if not logins:
                self.add("auth-default-off-no-login", "default 가 꺼졌고 비밀번호(또는 nopass)를 가진 켜진 사용자가 없다 — 아무도 접속할 수 없다",
                         d.source or self.b.label, d.line, "default")

        rp = self.d("requirepass")
        user_default = next((x for x in self.conf.all("user") if len(x.args) > 1 and x.args[1] == "default"), None) if self.conf else None
        aclfile_d = self.d("aclfile")
        rp_value = rp.args[1] if rp is not None and len(rp.args) > 1 else ""
        if rp is not None:
            if rp_value == "":
                self.add("auth-requirepass-empty", "requirepass 가 빈 문자열이다 — 비밀번호를 지운 것과 같다", rp.file, rp.line, "requirepass")
            else:
                if len(rp_value) < 16 or _variety(rp_value) <= 2:
                    self.add("auth-requirepass-weak", f"requirepass 가 {len(rp_value)}자 · 글자 종류 {_variety(rp_value)}가지 — 16자 이상 무작위를 권한다",
                             rp.file, rp.line, "requirepass")
                if rp_value.lower() in COMMON_PASSWORDS:
                    self.add("auth-requirepass-common", "requirepass 가 흔히 쓰는 비밀번호 목록에 있다", rp.file, rp.line, "requirepass")
            if user_default is not None:
                self.add("auth-requirepass-shadowed", "requirepass 와 `user default` 줄이 함께 있다 — user default 줄이 default 사용자를 처음부터 다시 만들어 비밀번호가 사라진다",
                         user_default.file, user_default.line, "user default")
                if len(user_default.args) > 2 and user_default.args[2].lower() == "off":
                    self.add("auth-default-off-with-requirepass", "user default off + requirepass — 그 비밀번호로 AUTH 해도 WRONGPASS 가 난다",
                             user_default.file, user_default.line, "user default off")
            if aclfile_d is not None and rp_value:
                self.add("auth-requirepass-with-aclfile", "aclfile 을 읽으면 default 사용자를 파일 기준으로 다시 만들기 때문에 requirepass 는 무시된다",
                         rp.file, rp.line, "requirepass")

        if self.acl is not None:
            has_default = any(u.name == "default" for u in self.acl.entries)
            if not has_default and not self.acl.empty:
                self.add("auth-aclfile-default-open", "aclfile 에 `user default` 줄이 없다 — default 는 내장값(on nopass ~* &* +@all) 그대로 남아 서버가 활짝 열려 있다",
                         self.acl.name, 0, "default")
            elif not has_default and self.acl.empty:
                self.add("auth-aclfile-default-open", "빈 aclfile — default 는 내장값(on nopass ~* &* +@all) 그대로 남아 서버가 활짝 열려 있다",
                         self.acl.name, 0, "default")

    def danger_checks(self):
        for name, yes_rule, local_rule in (
            ("enable-debug-command", "danger-enable-debug-yes", "danger-enable-debug-local"),
            ("enable-module-command", "danger-enable-module-yes", "danger-enable-module-local"),
            ("enable-protected-configs", "danger-enable-protected-configs-yes", "danger-enable-protected-configs-local"),
        ):
            d = self.d(name)
            if d is None or len(d.args) < 2:
                continue
            v = d.args[1].lower()
            if v == "yes":
                self.add(yes_rule, f"{name} yes", d.file, d.line, name)
            elif v == "local":
                self.add(local_rule, f"{name} local", d.file, d.line, name)

        d = self.default
        if d is not None and d.enabled and d.grants_all_commands() and not d.errors:
            reachable = (self.bind["explicit"] and not self.bind["loopback_only"]) or (not self.bind["explicit"])
            if reachable and (d.passwords and not d.nopass):
                self.add("danger-default-allcommands-remote", "default 사용자가 +@all(~* &*) 인데 원격에 닿는다 — 비밀번호가 있어도 관리자 한 벌 자격 증명이다",
                         d.source or self.b.label, d.line, "default")

        lt = self.d("lua-time-limit")
        if lt is not None and len(lt.args) > 1:
            v = _to_int(lt.args[1])
            if v is not None and v > 5000:
                self.add("danger-lua-time-limit-high", f"lua-time-limit {v}ms — 기본 5000ms 보다 크다", lt.file, lt.line, "lua-time-limit")
        pmb = self.d("proto-max-bulk-len")
        if pmb is not None and len(pmb.args) > 1:
            v = parse_memory(pmb.args[1])
            if v is not None and v > 512 * 1024 * 1024:
                self.add("danger-proto-max-bulk-len-high", f"proto-max-bulk-len {pmb.args[1]} — 512mb 보다 크다", pmb.file, pmb.line, "proto-max-bulk-len")
        for lm in (self.conf.all("loadmodule") if self.conf else []):
            self.add("danger-loadmodule-present", f"loadmodule {' '.join(lm.args[1:])} — 모듈 코드는 판정하지 않는다", lm.file, lm.line, "loadmodule")
        dd = self.d("dir")
        if dd is not None and len(dd.args) > 1:
            p = dd.args[1].rstrip("/") or "/"
            if p in ("/", "/tmp", "/var/tmp", "/dev/shm"):
                self.add("danger-dir-unsafe", f"dir '{dd.args[1]}' — 루트이거나 공용 임시 디렉터리다", dd.file, dd.line, "dir")
        mm = _to_int(self.val("maxmemory", "0") or "0") or 0
        if mm == 0:
            mmd = self.d("maxmemory")
            self.add("danger-maxmemory-zero", "maxmemory 0 — 메모리 상한이 없다 (상한이 없으면 커널이 프로세스를 죽인다)",
                     mmd.file if mmd else (self.conf.files[0] if self.conf.files else ""), mmd.line if mmd else 0, "maxmemory")

    def persist_checks(self):
        ao = self.boolv("appendonly", False)
        save = self.val("save", "")
        if ao:
            af = self.d("appendfsync")
            if af is not None and len(af.args) > 1:
                v = af.args[1].lower()
                if v == "no":
                    self.add("persist-appendfsync-no", "appendonly yes + appendfsync no — 최대 30초가 유실될 수 있다", af.file, af.line, "appendfsync")
                elif v == "always":
                    self.add("persist-appendfsync-always", "appendfsync always — 쓰기마다 fsync 라 느리다", af.file, af.line, "appendfsync")
            pct = self.d("auto-aof-rewrite-percentage")
            if pct is not None and len(pct.args) > 1 and _to_int(pct.args[1]) == 0:
                self.add("persist-aof-rewrite-off", "appendonly yes + auto-aof-rewrite-percentage 0 — AOF 가 무한히 커진다", pct.file, pct.line, "auto-aof-rewrite-percentage")
            pre = self.d("aof-use-rdb-preamble")
            if pre is not None and len(pre.args) > 1 and pre.args[1].lower() == "no":
                self.add("persist-aof-rdb-preamble-no", "aof-use-rdb-preamble no — 복구·재작성이 느리다", pre.file, pre.line, "aof-use-rdb-preamble")
            tr = self.d("aof-load-truncated")
            if tr is not None and len(tr.args) > 1 and tr.args[1].lower() == "yes":
                self.add("persist-aof-load-truncated-yes", "aof-load-truncated yes — 잘린 AOF 를 그대로 불러 일부만 있는 상태로 뜬다", tr.file, tr.line, "aof-load-truncated")
        else:
            if save == "":
                sd = self.d("save")
                self.add("persist-no-persistence", "save \"\" + appendonly no — 영속화가 꺼져 있다(캐시면 괜찮다)",
                         sd.file if sd else (self.conf.files[0] if self.conf.files else ""), sd.line if sd else 0, "save")
        sw = self.d("stop-writes-on-bgsave-error")
        if sw is not None and len(sw.args) > 1 and sw.args[1].lower() == "no":
            self.add("persist-stop-writes-no", "stop-writes-on-bgsave-error no — RDB 저장이 실패해도 쓰기를 계속 받는다", sw.file, sw.line, "stop-writes-on-bgsave-error")
        rc = self.d("rdbchecksum")
        if rc is not None and len(rc.args) > 1 and rc.args[1].lower() == "no":
            self.add("persist-rdbchecksum-no", "rdbchecksum no — 깨진 RDB 를 검사하지 않는다", rc.file, rc.line, "rdbchecksum")
        rcomp = self.d("rdbcompression")
        if rcomp is not None and len(rcomp.args) > 1 and rcomp.args[1].lower() == "no":
            self.add("persist-rdbcompression-no", "rdbcompression no — 덤프가 커진다", rcomp.file, rcomp.line, "rdbcompression")
        sdp = self.val("sanitize-dump-payload", "no")
        if sdp == "no":
            sd = self.d("sanitize-dump-payload")
            self.add("persist-sanitize-dump-payload-no", "sanitize-dump-payload no — RESTORE 페이로드를 검사하지 않는다 (기본값 no, yes 로 두는 편이 안전)",
                     sd.file if sd else (self.conf.files[0] if self.conf.files else ""), sd.line if sd else 0, "sanitize-dump-payload")
        rw = self.d("replica-ignore-disk-write-errors")
        if rw is not None and len(rw.args) > 1 and rw.args[1].lower() == "yes":
            self.add("persist-replica-ignore-disk-errors", "replica-ignore-disk-write-errors yes — 복제본 디스크 오류를 조용히 넘긴다", rw.file, rw.line, "replica-ignore-disk-write-errors")
        for sd in (self.conf.all("save") if self.conf else []):
            if len(sd.args) == 3:
                sec = _to_int(sd.args[1])
                if sec is not None and 0 < sec < 10:
                    self.add("persist-save-too-frequent", f"save {sd.args[1]} {sd.args[2]} — 간격이 10초 미만이다", sd.file, sd.line, "save")

    def repl_checks(self):
        ro = self.d("replicaof")
        master_host = ""
        if ro is not None and len(ro.args) >= 3 and ro.args[1].lower() != "no":
            master_host = ro.args[1]
            ma = self.d("masterauth")
            ma_val = ma.args[1] if ma is not None and len(ma.args) > 1 else ""
            mu = self.d("masteruser")
            mu_val = mu.args[1] if mu is not None and len(mu.args) > 1 else ""
            if not ma_val:
                self.add("repl-replicaof-no-masterauth", f"replicaof {ro.args[1]} {ro.args[2]} 인데 masterauth 가 없다 — 마스터가 비밀번호를 요구하면 복제가 SYNC 를 못 한다",
                         ro.file, ro.line, "replicaof")
                if mu_val:
                    self.add("repl-masteruser-without-masterauth", "masteruser 만 있고 masterauth 가 없다 — 비밀번호가 없으면 masteruser 는 쓰이지 않는다", mu.file, mu.line, "masteruser")
            else:
                if len(ma_val) < 16 or _variety(ma_val) <= 2 or ma_val.lower() in COMMON_PASSWORDS:
                    self.add("repl-masterauth-weak", f"masterauth 가 {len(ma_val)}자 — 16자 이상 무작위를 권한다", ma.file, ma.line, "masterauth")
            if master_host.lower() in ("127.0.0.1", "::1", "localhost"):
                self.add("repl-replicaof-loopback", f"replicaof 대상이 로컬({master_host})이다 — 같은 호스트의 다른 인스턴스인지 확인", ro.file, ro.line, "replicaof")
        rro = self.d("replica-read-only")
        if rro is not None and len(rro.args) > 1 and rro.args[1].lower() == "no":
            self.add("repl-replica-read-only-no", "replica-read-only no — 복제본에 직접 쓸 수 있다", rro.file, rro.line, "replica-read-only")
        rp = self.d("replica-priority")
        if rp is not None and len(rp.args) > 1 and _to_int(rp.args[1]) == 0:
            self.add("repl-replica-priority-zero", "replica-priority 0 — 마스터로 승격되지 않는다", rp.file, rp.line, "replica-priority")
        ss = self.d("replica-serve-stale-data")
        if ss is not None and len(ss.args) > 1 and ss.args[1].lower() == "no":
            self.add("repl-serve-stale-data-no", "replica-serve-stale-data no — 복제가 끊긴 동안 읽기가 모두 오류를 돌려준다", ss.file, ss.line, "replica-serve-stale-data")

    def tls_checks(self):
        tls_port = self.intv("tls-port", 0)
        if tls_port == 0:
            return
        tp = self.d("tls-port")
        cert = self.d("tls-cert-file")
        key = self.d("tls-key-file")
        cert_v = cert.args[1] if cert is not None and len(cert.args) > 1 else ""
        key_v = key.args[1] if key is not None and len(key.args) > 1 else ""
        if not cert_v or not key_v:
            self.add("tls-port-without-cert", f"tls-port {tls_port} 인데 {'tls-cert-file' if not cert_v else 'tls-key-file'} 이 없다 — Redis 가 TLS 설정 실패로 시작을 멈춘다",
                     (cert or key or tp).file, (cert or key or tp).line, "tls")
        ac = self.val("tls-auth-clients", "yes")
        ca_file = self.d("tls-ca-cert-file")
        ca_dir = self.d("tls-ca-cert-dir")
        ca_file_v = ca_file.args[1] if ca_file is not None and len(ca_file.args) > 1 else ""
        ca_dir_v = ca_dir.args[1] if ca_dir is not None and len(ca_dir.args) > 1 else ""
        if ac != "no" and not ca_file_v and not ca_dir_v:
            self.add("tls-ca-missing", f"tls-auth-clients {ac} 인데 tls-ca-cert-file 도 tls-ca-cert-dir 도 없다 — Redis 가 TLS 설정 실패로 시작을 멈춘다",
                     (ca_file or tp).file, (ca_file or tp).line, "tls")
        acd = self.d("tls-auth-clients")
        if acd is not None and len(acd.args) > 1:
            v = acd.args[1].lower()
            if v == "no":
                self.add("tls-auth-clients-no", "tls-auth-clients no — 클라이언트 인증서를 요구하지 않는다", acd.file, acd.line, "tls-auth-clients")
            elif v == "optional":
                self.add("tls-auth-clients-optional", "tls-auth-clients optional — 인증서가 없어도 받는다", acd.file, acd.line, "tls-auth-clients")
        tp_dir = self.d("tls-protocols")
        if tp_dir is not None and len(tp_dir.args) > 1:
            proto = tp_dir.args[1]
            tokens = [t.strip() for t in proto.replace(",", " ").split() if t.strip()]
            old = [t for t in tokens if t in ("TLSv1", "TLSv1.1", "SSLv3", "SSLv2")]
            if old:
                self.add("tls-protocols-old", f"tls-protocols 에 {' · '.join(old)} — TLSv1.2 이상만 허용한다", tp_dir.file, tp_dir.line, "tls-protocols")
        tcp = self.d("tls-ciphers")
        if tcp is not None and len(tcp.args) > 1:
            weak = _weak_ciphers(tcp.args[1])
            if weak:
                self.add("tls-ciphers-weak", f"tls-ciphers 에 약한 암호 — {', '.join(weak[:6])}", tcp.file, tcp.line, "tls-ciphers")

    def cluster_checks(self):
        if not self.boolv("cluster-enabled", False):
            return
        nt = self.d("cluster-node-timeout")
        if nt is not None and len(nt.args) > 1:
            v = _to_int(nt.args[1])
            if v is not None and v < 5000:
                self.add("cluster-node-timeout-low", f"cluster-node-timeout {v}ms — 5000ms 보다 짧다(기본 15000)", nt.file, nt.line, "cluster-node-timeout")
        fc = self.d("cluster-require-full-coverage")
        if fc is not None and len(fc.args) > 1 and fc.args[1].lower() == "no":
            self.add("cluster-require-full-coverage-no", "cluster-require-full-coverage no — 일부 슬롯이 죽어도 응답을 받는다", fc.file, fc.line, "cluster-require-full-coverage")
        rd = self.d("cluster-allow-reads-when-down")
        if rd is not None and len(rd.args) > 1 and rd.args[1].lower() == "yes":
            self.add("cluster-allow-reads-when-down-yes", "cluster-allow-reads-when-down yes — 내려간 상태에서도 읽기를 받는다", rd.file, rd.line, "cluster-allow-reads-when-down")

    def hygiene_checks(self):
        daemon = self.boolv("daemonize", False)
        lf = self.d("logfile")
        lf_val = lf.args[1] if lf is not None and len(lf.args) > 1 else ""
        if daemon and not lf_val:
            self.add("hyg-daemonize-no-logfile", "daemonize yes 인데 logfile 이 비어 있다 — 데몬으로 뜨면 로그를 잃는다",
                     lf.file if lf else (self.d("daemonize").file if self.d("daemonize") else ""),
                     lf.line if lf else (self.d("daemonize").line if self.d("daemonize") else 0), "logfile")
        elif not lf_val:
            self.add("hyg-logfile-empty", "logfile 이 비어 있다 — 로그가 stdout 으로 간다", lf.file if lf else "", lf.line if lf else 0, "logfile")
        pf = self.d("pidfile")
        pf_val = pf.args[1] if pf is not None and len(pf.args) > 1 else ""
        if daemon and not pf_val:
            self.add("hyg-daemonize-no-pidfile", "daemonize yes 인데 pidfile 이 비어 있다", (pf or self.d("daemonize")).file, (pf or self.d("daemonize")).line, "pidfile")
        ll = self.d("loglevel")
        if ll is not None and len(ll.args) > 1:
            v = ll.args[1].lower()
            if v == "debug":
                self.add("hyg-loglevel-debug", "loglevel debug — 모든 명령을 기록한다", ll.file, ll.line, "loglevel")
            elif v == "nothing":
                self.add("hyg-loglevel-nothing", "loglevel nothing — 로그를 남기지 않는다", ll.file, ll.line, "loglevel")
        sl = self.d("slowlog-log-slower-than")
        if sl is not None and len(sl.args) > 1:
            v = _to_int(sl.args[1])
            if v is not None and v < 0:
                self.add("hyg-slowlog-disabled", "slowlog-log-slower-than 이 음수 — 슬로우 로그를 끈다", sl.file, sl.line, "slowlog-log-slower-than")
            elif v is not None and v > 100000:
                self.add("hyg-slowlog-threshold-high", f"slowlog-log-slower-than {v}µs — 100ms 보다 크다", sl.file, sl.line, "slowlog-log-slower-than")
        lm = self.intv("latency-monitor-threshold", 0)
        if lm == 0:
            lmd = self.d("latency-monitor-threshold")
            self.add("hyg-latency-monitor-off", "latency-monitor-threshold 0 — 지연 모니터가 꺼져 있다(100 같은 값을 둔다)",
                     lmd.file if lmd else (self.conf.files[0] if self.conf.files else ""), lmd.line if lmd else 0, "latency-monitor-threshold")
        to = self.intv("timeout", 0)
        if to == 0:
            tod = self.d("timeout")
            self.add("hyg-timeout-zero", "timeout 0 — 놀고 있는 연결을 닫지 않는다",
                     tod.file if tod else (self.conf.files[0] if self.conf.files else ""), tod.line if tod else 0, "timeout")
        tk = self.intv("tcp-keepalive", 300)
        if tk == 0:
            tkd = self.d("tcp-keepalive")
            self.add("hyg-tcp-keepalive-zero", "tcp-keepalive 0 — 끊긴 상대를 감지하지 않는다", tkd.file if tkd else "", tkd.line if tkd else 0, "tcp-keepalive")
        mc = self.intv("maxclients", 10000)
        if mc > 10000:
            mcd = self.d("maxclients")
            self.add("hyg-maxclients-high", f"maxclients {mc} — ulimit 한도에 걸려 클라이언트를 거절할 수 있다", mcd.file if mcd else "", mcd.line if mcd else 0, "maxclients")

    # ------------------------------------------------------------------ ACL 파일
    def aclfile_checks(self):
        acl = self.acl
        if acl.empty:
            self.add("acl-file-empty", "ACL 파일에 사용자가 하나도 없다 — 빈 줄뿐이다", acl.name, 0)
    def user_checks(self):
        if self.conf is not None and self.val("acl-pubsub-default", "resetchannels") == "allchannels":
            d = self.d("acl-pubsub-default")
            if d is not None:
                self.add("acl-pubsub-default-allchannels", "acl-pubsub-default allchannels — 새 사용자가 기본으로 모든 채널(&*)을 받는다", d.file, d.line, "acl-pubsub-default")
        for user in self.users.values():
            self.user_one(user)

    def user_one(self, u: AclUser):
        f = u.source or self.b.label
        # 선언 오류
        for e in u.errors:
            r = get_rule(e.rule)
            if r is None:
                continue
            self.findings.append(Finding(e.rule, r.area, r.severity, r.title, e.message, f, u.line, u.name))
        if u.name == "":
            self.add("acl-user-empty-name", "사용자 이름이 비어 있다 — Redis 는 받지만 이름 없는 사용자다", f, u.line, '""')
        is_default = u.name == "default"

        # 비밀번호 토큰(평문·해시) — 꺼진 사용자도 파일에 남은 비밀은 본다
        self._password_checks(u, f)

        if is_default:
            if u.enabled and u.nopass and not u.errors:
                self.add("acl-default-nopass", "default 사용자가 on+nopass 다 — 이름만 대고 누구나 붙는다", f, u.line, "default")
        else:
            if not u.enabled:
                self.add("acl-user-off", f"사용자 '{u.name}' 이 off 다", f, u.line, u.name)
        if not u.enabled or u.errors:
            return

        if not is_default:
            if u.nopass:
                self.add("acl-user-nopass", f"사용자 '{u.name}' 이 nopass — 이름만 알면 비밀번호 없이 로그인한다", f, u.line, u.name)
            elif not u.passwords:
                self.add("acl-user-on-no-password", f"사용자 '{u.name}' 이 on 인데 비밀번호가 없다 — 아무도 로그인할 수 없다", f, u.line, u.name)

        # 넓은 권한 — 암묵 default 는 선언한 경우에만 본다
        broad = (not is_default) or u.defined
        allowed_names: list[str] = []
        if self.db.commands:
            allowed_names = [n for n in _layer_allowed(self.db, u.rules, u, skip_containers=self.db) if self.db.commands[n].is_dangerous or True]
        if broad:
            if u.allkeys:
                self.add("acl-allkeys", f"사용자 '{u.name}' 이 모든 키(~*)에 접근한다", f, u.line, u.name)
            else:
                ro_all = [k for k in u.keys if k.pattern == "*" and k.read and not k.write]
                if ro_all:
                    self.add("acl-allkeys-readonly", f"사용자 '{u.name}' 이 모든 키를 읽기만 한다(%R~*)", f, u.line, u.name)
            if u.allchannels:
                self.add("acl-allchannels", f"사용자 '{u.name}' 이 모든 채널(&*)에 접근한다", f, u.line, u.name)
            if u.grants_all_commands():
                self.add("acl-allcommands", f"사용자 '{u.name}' 이 모든 명령(+@all)을 쓴다", f, u.line, u.name)
            if u.grants_all_commands() and u.allkeys:
                self.add("acl-admin-equivalent", f"사용자 '{u.name}' 이 관리자와 같다 — 모든 명령 + 모든 키", f, u.line, u.name)

        if self.db.commands:
            allowed = _allowed_union(self.db, u)
            dangerous = sorted(n for n in allowed if self.db.commands[n].is_dangerous)
            admin = sorted(n for n in allowed if self.db.commands[n].is_admin)
            keyeds = sorted(n for n in allowed if self.db.commands[n].needs_keys)
            pubsubs = sorted(n for n in allowed if self.db.commands[n].is_pubsub)
            if broad and dangerous:
                self.add("acl-dangerous-allowed", f"사용자 '{u.name}' 에게 위험(@dangerous) 명령 {len(dangerous)}개가 허용된다 — {', '.join(dangerous[:7])}{' …' if len(dangerous) > 7 else ''}",
                         f, u.line, u.name)
            if broad and admin:
                self.add("acl-admin-allowed", f"사용자 '{u.name}' 에게 관리(@admin) 명령 {len(admin)}개가 허용된다 — {', '.join(admin[:7])}{' …' if len(admin) > 7 else ''}",
                         f, u.line, u.name)
            if not allowed:
                self.add("acl-user-no-commands", f"사용자 '{u.name}' 이 켜져 있는데 허용된 명령이 하나도 없다", f, u.line, u.name)
            # 층마다 키·채널·방향 확인
            for idx, label, rules, state in _layers(u):
                layer_allowed = _layer_allowed(self.db, rules, state, skip_containers=self.db)
                lk = [n for n in layer_allowed if self.db.commands[n].needs_keys]
                lp = [n for n in layer_allowed if self.db.commands[n].is_pubsub]
                if lk and not state.allkeys and not state.keys:
                    self.add("acl-commands-without-keys", f"사용자 '{u.name}' {label}: 키가 필요한 명령 {len(lk)}개({', '.join(lk[:5])}…)를 허용했는데 키 패턴이 없다 — 키 권한에서 막혀 아무 효과가 없다",
                             f, u.line, u.name)
                if lp and not state.allchannels and not state.channels:
                    self.add("acl-pubsub-without-channels", f"사용자 '{u.name}' {label}: pub/sub 명령 {len(lp)}개({', '.join(lp[:5])}…)를 허용했는데 채널 패턴이 없다 — 채널 권한에서 막힌다",
                             f, u.line, u.name)
                if state.keys and not state.allkeys and lk:
                    has_read = any(k.read for k in state.keys)
                    has_write = any(k.write for k in state.keys)
                    blocked = []
                    for n in lk:
                        e = self.db.commands[n]
                        if e.is_write and not has_write:
                            blocked.append(n)
                        elif e.is_readonly and not has_read and not e.is_write:
                            blocked.append(n)
                    if blocked:
                        self.add("acl-keyflags-block-commands", f"사용자 '{u.name}' {label}: 키 패턴 방향(%R/%W) 때문에 막히는 명령 {len(blocked)}개 — {', '.join(sorted(set(blocked))[:6])}",
                                 f, u.line, u.name)
            # 패턴 폭
            broad_keys, broad_chans = [], []
            for _idx, _label, _rules, state in _layers(u):
                if not state.allkeys:
                    for k in state.keys:
                        if _pattern_prefix_len(k.pattern) < 3 and any(c in k.pattern for c in "*?["):
                            broad_keys.append(k.token())
                if not state.allchannels:
                    for c in state.channels:
                        if _pattern_prefix_len(c) < 3 and any(ch in c for ch in "*?["):
                            broad_chans.append("&" + c)
            if broad and broad_keys:
                self.add("acl-key-pattern-broad", f"사용자 '{u.name}' 의 키 패턴이 사실상 모든 키다 — {', '.join(dict.fromkeys(broad_keys))}", f, u.line, u.name)
            if broad and broad_chans:
                self.add("acl-channel-pattern-broad", f"사용자 '{u.name}' 의 채널 패턴이 사실상 모든 채널이다 — {', '.join(dict.fromkeys(broad_chans))}", f, u.line, u.name)
            # 선택자
            for idx, sel in enumerate(u.selectors, start=1):
                all_rule = None
                for r in sel.rules:
                    if r.kind == "all":
                        all_rule = r
                if all_rule is not None and all_rule.op == "+" and sel.allkeys:
                    self.add("acl-selector-broad", f"사용자 '{u.name}' 선택자 {idx}: 모든 명령 + 모든 키 — 사실상 관리자다", f, u.line, u.name)
                if not any(r.op == "+" for r in sel.rules):
                    self.add("acl-selector-no-commands", f"사용자 '{u.name}' 선택자 {idx}: 허용한 명령이 없다 — 아무것도 허용하지 않는다", f, u.line, u.name)

    def _password_checks(self, u: AclUser, f: str):
        if not u.raw:
            return
        from .conf import split_args
        args = split_args(u.raw) or []
        for tok in args[2:]:
            tok = tok.strip()
            if tok.startswith("(") or tok.endswith(")"):
                tok = tok.strip("()")
            if not tok:
                continue
            if tok.startswith(">") and len(tok) > 1:
                pw = tok[1:]
                self.add("acl-plaintext-password", f"사용자 '{u.name}' 의 비밀번호가 평문 `>` 로 적혀 있다 — `#<SHA-256>` 해시로 바꾼다", f, u.line, u.name)
                if len(pw) < 16:
                    self.add("acl-password-short", f"사용자 '{u.name}' 의 평문 비밀번호가 {len(pw)}자 — 16자 미만이다", f, u.line, u.name)
                if pw.lower() in COMMON_PASSWORDS:
                    self.add("acl-password-common", f"사용자 '{u.name}' 의 평문 비밀번호가 흔히 쓰는 말 목록에 있다", f, u.line, u.name)
            elif tok.startswith("#") and len(tok) == 65:
                h = tok[1:]
                if h in COMMON_HASHES:
                    self.add("acl-hash-weak", f"사용자 '{u.name}' 의 비밀번호 해시가 흔한 비밀번호의 SHA-256 이다 — 그대로 드러난다", f, u.line, u.name)


# --------------------------------------------------------------------------- 보조


def _variety(text: str) -> int:
    kinds = 0
    if any(c.islower() for c in text):
        kinds += 1
    if any(c.isupper() for c in text):
        kinds += 1
    if any(c.isdigit() for c in text):
        kinds += 1
    if any(not c.isalnum() for c in text):
        kinds += 1
    return kinds


def _to_int(text: str) -> int | None:
    try:
        return int(text.strip())
    except (ValueError, AttributeError):
        return None


def _weak_ciphers(text: str) -> list[str]:
    out = []
    for tok in text.replace(":", " ").replace(",", " ").split():
        up = tok.upper()
        if any(bad in up for bad in ("RC4", "3DES", "DES-CBC3", "NULL", "EXPORT", "MD5", "RC2",
                                      "IDEA", "SEED", "ANON", "DES40", "DES-CBC")):
            out.append(tok)
    return out


def _layers(u: AclUser):
    yield "root", "root", u.rules, u
    for i, sel in enumerate(u.selectors, start=1):
        yield i, f"selector {i}", sel.rules, sel


def _layer_allowed(db: CommandDB, rules, state, skip_containers) -> list[str]:
    out = []
    for name, entry in db.commands.items():
        if entry.is_subcommand:
            cmd, sub = entry.parent, entry.sub
        else:
            if skip_containers.is_container(name):
                continue  # 컨테이너 명령 자체는 실행되지 않는다 — 하위 명령으로 센다
            cmd, sub = name, None
        ok, _ = rule_allows(rules, cmd, sub, None, entry)
        if ok:
            out.append(name)
    return out


def _allowed_union(db: CommandDB, u: AclUser) -> set[str]:
    names: set[str] = set()
    for _i, _label, rules, state in _layers(u):
        names.update(_layer_allowed(db, rules, state, skip_containers=db))
    return names


def _pattern_prefix_len(pattern: str) -> int:
    n = 0
    for ch in pattern:
        if ch in "*?[":
            break
        n += 1
    return n


# --------------------------------------------------------------------------- 진입점


def audit_bundle(bundle: Bundle, db: CommandDB | None = None) -> AuditResult:
    db = db or load_db()
    linter = _Linter(bundle, db)
    findings = linter.run()
    summary = summarize(findings)
    stats = _stats(bundle, db)
    return AuditResult(score=summary["score"], verdict=summary["verdict"], counts=summary["counts"],
                       findings=findings, area_counts=summary["area_counts"],
                       rule_count=len(RULE_MAP), stats=stats, label=bundle.label,
                       bundle=bundle, effective=linter.eff)


def _stats(bundle: Bundle, db: CommandDB) -> dict:
    conf = bundle.conf
    users = bundle.users
    return {
        "files": (conf.files if conf else []) + ([bundle.acl.name] if bundle.acl else []),
        "directives": len(conf.directives) if conf else 0,
        "includes": len(conf.includes) if conf else 0,
        "include_unresolved": sum(1 for x in (conf.includes if conf else []) if not x.get("resolved")),
        "comments": len(conf.comments) if conf else 0,
        "acl_entries": len(bundle.acl.entries) if bundle.acl else 0,
        "acl_lines": len(bundle.acl.line_kinds) if bundle.acl else 0,
        "users": len(users),
        "users_enabled": sum(1 for u in users.values() if u.enabled),
        "users_with_password": sum(1 for u in users.values() if u.passwords),
        "users_nopass": sum(1 for u in users.values() if u.nopass),
        "users_with_selectors": sum(1 for u in users.values() if u.selectors),
        "commands_known": len(db.commands),
        "params_known": len(db.params),
        "aclfile": bool(bundle.acl),
        "has_selectors": any(u.selectors for u in users.values()),
    }


def audit_paths(paths: list[str | Path], acl_path: str | Path | None = None,
                db: CommandDB | None = None) -> AuditResult:
    db = db or load_db()
    bundle = load_bundle(paths, acl_path=acl_path, db=db)
    return audit_bundle(bundle, db)


def audit_text(conf_text: str, conf_name: str = "redis.conf", acl_text: str | None = None,
               acl_name: str = "users.acl", include_files: dict[str, str] | None = None,
               db: CommandDB | None = None) -> AuditResult:
    db = db or load_db()
    from .bundle import load_bundle_text
    bundle = load_bundle_text(conf_text, conf_name, acl_text, acl_name, include_files, db=db)
    return audit_bundle(bundle, db)


def compare_audits(before: AuditResult, after: AuditResult) -> dict:
    b_rules = {f.rule: f for f in before.findings}
    a_rules = {f.rule: f for f in after.findings}
    resolved = sorted(set(b_rules) - set(a_rules))
    new = sorted(set(a_rules) - set(b_rules))
    persisted = sorted(set(a_rules) & set(b_rules))
    return {
        "before": {"score": before.score, "verdict": before.verdict, "counts": before.counts,
                   "findings": len(before.findings)},
        "after": {"score": after.score, "verdict": after.verdict, "counts": after.counts,
                  "findings": len(after.findings)},
        "resolved_rules": resolved,
        "new_rules": new,
        "persisted_rules": persisted,
        "resolved_findings": len(before.findings) - len(after.findings),
        "counts_delta": {k: after.counts[k] - before.counts[k] for k in SEVERITY_ORDER},
    }
