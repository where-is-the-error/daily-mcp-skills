"""달력 파일(.ics) 내보내기 — 새 파일에만, UTC 로."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from cron_guard import ics as icsmod
from cron_guard.model import Entry, GuardError
from conftest import tab

START = datetime(2026, 12, 1, tzinfo=timezone.utc)


def entries(text: str) -> list[Entry]:
    return tab(text).scheduled()


class TestBuild:
    def test_structure(self):
        payload = icsmod.build_ics(entries("0 3 * * * /bin/a\n"), START, days=3)
        assert payload.startswith("BEGIN:VCALENDAR")
        assert payload.rstrip().endswith("END:VCALENDAR")
        assert "VERSION:2.0" in payload
        assert payload.count("BEGIN:VEVENT") == 3

    def test_times_are_utc(self):
        payload = icsmod.build_ics(entries("0 3 * * * /bin/a\n"), START, days=1)
        # 03:00 KST = 18:00 UTC 전날
        assert "DTSTART:20261201T180000Z" in payload

    def test_summary_and_description(self):
        payload = icsmod.build_ics(entries("0 3 * * * /bin/backup.sh\n"), START, days=1)
        assert "SUMMARY:cron: /bin/backup.sh" in payload
        assert "DESCRIPTION:0 3 * * * · Asia/Seoul" in payload

    def test_escaping(self):
        payload = icsmod.build_ics(entries("0 3 * * * /bin/a 'x,y;z'\n"), START, days=1)
        assert "\\," in payload and "\\;" in payload

    def test_duration_sets_end(self):
        payload = icsmod.build_ics(entries("# duration: 30m\n0 3 * * * /bin/a\n"), START, days=1)
        assert "DTEND:20261201T183000Z" in payload

    def test_reboot_is_skipped(self):
        payload = icsmod.build_ics(entries("@reboot /bin/a\n"), START, days=3)
        assert "BEGIN:VEVENT" not in payload

    def test_naive_start_is_utc(self):
        payload = icsmod.build_ics(entries("0 3 * * * /bin/a\n"), datetime(2026, 12, 1), days=1)
        assert "DTSTART:20261201T180000Z" in payload


class TestWrite:
    def test_writes_new_file(self, tmp_path):
        path, count = icsmod.write_ics(entries("0 3 * * * /bin/a\n"), tmp_path / "a.ics", START, days=3)
        assert path.exists()
        assert count == 3
        assert "BEGIN:VCALENDAR" in path.read_text(encoding="utf-8")

    def test_refuses_to_overwrite(self, tmp_path):
        target = tmp_path / "a.ics"
        target.write_text("keep me", encoding="utf-8")
        with pytest.raises(GuardError):
            icsmod.write_ics(entries("0 3 * * * /bin/a\n"), target, START, days=1)
        assert target.read_text(encoding="utf-8") == "keep me"

    def test_creates_folder(self, tmp_path):
        path, _ = icsmod.write_ics(entries("0 3 * * * /bin/a\n"), tmp_path / "sub" / "a.ics", START, days=1)
        assert path.exists()
