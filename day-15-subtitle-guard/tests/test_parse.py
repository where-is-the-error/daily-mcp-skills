"""읽기 — 문법을 벗어난 파일도 읽고, 짐작한 것은 전부 기록하는지."""

from __future__ import annotations

import pytest

from conftest import ms_ts
from subtitle_guard import parse
from subtitle_guard.parse import decode_bytes, detect_format, parse_file, parse_scenes, parse_text


def codes(sub) -> list[str]:
    return [warning.code for warning in sub.warnings]


class TestSRT:
    def test_basic(self):
        sub = parse_text("1\n00:00:01,000 --> 00:00:03,500\n안녕하세요\n")
        assert len(sub.cues) == 1
        assert sub.cues[0].start == 1000
        assert sub.cues[0].end == 3500
        assert sub.cues[0].text == "안녕하세요"
        assert sub.format == "srt"

    def test_multiline_text(self):
        sub = parse_text("1\n00:00:01,000 --> 00:00:03,000\n첫 줄\n둘째 줄\n")
        assert sub.cues[0].lines == ("첫 줄", "둘째 줄")
        assert sub.cues[0].text == "첫 줄 둘째 줄"

    def test_two_cues(self):
        text = "1\n00:00:01,000 --> 00:00:02,000\n가\n\n2\n00:00:02,000 --> 00:00:03,000\n나\n"
        sub = parse_text(text)
        assert [cue.text for cue in sub.cues] == ["가", "나"]

    def test_missing_index(self):
        sub = parse_text("00:00:01,000 --> 00:00:02,000\n가\n")
        assert len(sub.cues) == 1
        assert sub.cues[0].source_index is None

    def test_stray_index_is_warned(self):
        sub = parse_text("1\n\n2\n00:00:01,000 --> 00:00:02,000\n가\n")
        assert "stray-index" in codes(sub)
        assert len(sub.cues) == 1

    def test_duplicate_index(self):
        text = "1\n00:00:01,000 --> 00:00:02,000\n가\n\n1\n00:00:02,000 --> 00:00:03,000\n나\n"
        sub = parse_text(text)
        assert [cue.source_index for cue in sub.cues] == [1, 1]

    def test_out_of_order_cues(self):
        text = "2\n00:00:05,000 --> 00:00:06,000\n나\n\n1\n00:00:01,000 --> 00:00:02,000\n가\n"
        sub = parse_text(text)
        assert [cue.text for cue in sub.cues] == ["나", "가"]

    def test_dot_separator(self):
        sub = parse_text("1\n00:00:01.250 --> 00:00:02.750\n가\n")
        assert sub.cues[0].start == 1250
        assert sub.cues[0].end == 2750

    def test_mixed_separator_warning(self):
        sub = parse_text("1\n00:00:01,250 --> 00:00:02.750\n가\n")
        assert "mixed-separator" in codes(sub)

    def test_short_millis(self):
        sub = parse_text("1\n00:00:01,5 --> 00:00:02,50\n가\n")
        assert sub.cues[0].start == 1500
        assert sub.cues[0].end == 2500

    def test_hours_over_99(self):
        sub = parse_text("1\n100:00:01,000 --> 100:00:02,000\n가\n")
        assert sub.cues[0].start == 100 * 3_600_000 + 1000

    def test_blank_line_inside_cue(self):
        text = "1\n00:00:01,000 --> 00:00:03,000\n첫 줄\n\n둘째 줄\n\n2\n00:00:03,000 --> 00:00:04,000\n다\n"
        sub = parse_text(text)
        assert sub.cues[0].lines == ("첫 줄", "둘째 줄")
        assert "blank-line-in-cue" in codes(sub)
        assert len(sub.cues) == 2

    def test_glued_cues(self):
        text = "1\n00:00:01,000 --> 00:00:02,000\n가\n2\n00:00:02,000 --> 00:00:03,000\n나\n"
        sub = parse_text(text)
        assert len(sub.cues) == 2
        assert "glued-cues" in codes(sub)

    def test_coordinates_dropped(self):
        sub = parse_text("1\n00:00:01,000 --> 00:00:02,000  X1:040 X2:600 Y1:460 Y2:520\n가\n")
        assert sub.cues[0].settings == ""
        assert "srt-coords" in codes(sub)

    def test_empty_cue(self):
        sub = parse_text("1\n00:00:01,000 --> 00:00:02,000\n\n2\n00:00:02,000 --> 00:00:03,000\n나\n")
        assert sub.cues[0].blank
        assert "cue-empty" in codes(sub)

    def test_crlf_newline_detected(self):
        sub = parse_text("1\r\n00:00:01,000 --> 00:00:02,000\r\n가\r\n")
        assert sub.newline == "\r\n"
        assert sub.cues[0].text == "가"

    def test_no_cues_warning(self):
        sub = parse_text("이건 자막이 아니다\n")
        assert "no-cues" in codes(sub)


class TestVTT:
    def test_header_and_cue(self):
        text = "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\n안녕\n"
        sub = parse_text(text)
        assert sub.format == "vtt"
        assert sub.cues[0].start == 1000

    def test_note_and_style_skipped(self):
        text = ("WEBVTT\n\nNOTE 이건 메모\n\nSTYLE\n::cue { color: red }\n\n"
                "00:00:01.000 --> 00:00:02.000\n안녕\n")
        sub = parse_text(text)
        assert len(sub.cues) == 1
        assert "vtt-block" in codes(sub)

    def test_cue_identifier(self):
        text = "WEBVTT\n\nintro\n00:00:01.000 --> 00:00:02.000\n안녕\n"
        sub = parse_text(text)
        assert sub.cues[0].identifier == "intro"

    def test_settings_kept(self):
        text = "WEBVTT\n\n00:00:01.000 --> 00:00:02.000 align:start position:10%\n안녕\n"
        sub = parse_text(text)
        assert "align:start" in sub.cues[0].settings

    def test_detect_by_name(self):
        assert detect_format("아무 내용", "a.vtt") == "vtt"
        assert detect_format("WEBVTT\n", "a.srt") == "vtt"
        assert detect_format("1\n00:00:01,000 --> 00:00:02,000\n가\n") == "srt"


class TestEncoding:
    def test_utf8(self):
        text, name, note = decode_bytes("안녕".encode("utf-8"))
        assert (text, name, note) == ("안녕", "utf-8", "")

    def test_bom(self):
        text, name, note = decode_bytes("\ufeff안녕".encode("utf-8"))
        assert text == "안녕"
        assert name == "utf-8-sig"
        assert "BOM" in note

    def test_utf16(self):
        text, name, _ = decode_bytes("안녕".encode("utf-16"))
        assert text == "안녕"
        assert name == "utf-16"

    def test_cp949(self):
        text, name, note = decode_bytes("안녕하세요".encode("cp949"))
        assert text == "안녕하세요"
        assert name == "cp949"
        assert "구분할 수 없" in note

    def test_unknown_bytes_raise(self):
        with pytest.raises(UnicodeDecodeError):
            decode_bytes(b"\xff\xfe\xff\xff\xff")

    def test_parse_file_reports_bom(self, tmp_path):
        path = tmp_path / "a.srt"
        path.write_bytes("\ufeff1\n00:00:01,000 --> 00:00:02,000\n가\n".encode("utf-8"))
        sub = parse_file(path)
        assert sub.encoding == "utf-8-sig"
        assert "bom" in codes(sub)

    def test_parse_file_cp949(self, tmp_path):
        path = tmp_path / "b.srt"
        path.write_bytes("1\n00:00:01,000 --> 00:00:02,000\n한국어 자막\n".encode("cp949"))
        sub = parse_file(path)
        assert sub.encoding == "cp949"
        assert sub.cues[0].text == "한국어 자막"


class TestScenes:
    def test_scene_list(self):
        scenes = parse_scenes('[{"start": 0, "end": 3, "text": "인트로"}]')
        assert scenes[0].start == 0
        assert scenes[0].end == 3000
        assert scenes[0].text == "인트로"

    def test_scene_ms_keys(self):
        scenes = parse_scenes('[{"start_ms": 1200, "end_ms": 2400}]')
        assert (scenes[0].start, scenes[0].end) == (1200, 2400)

    def test_scene_timecode_string(self):
        scenes = parse_scenes('[{"start": "00:00:01,500", "end": "00:00:02,000"}]')
        assert scenes[0].start == 1500

    def test_scene_dict_payload(self):
        scenes = parse_scenes('{"scenes": [{"start": 1, "end": 2}]}')
        assert len(scenes) == 1

    def test_scene_sorted(self):
        scenes = parse_scenes('[{"start": 5, "end": 6}, {"start": 1, "end": 2}]')
        assert [scene.start for scene in scenes] == [1000, 5000]


def test_ms_format_roundtrip():
    sub = parse_text(f"1\n{ms_ts(3_723_004)} --> {ms_ts(3_724_004)}\n가\n")
    assert sub.cues[0].start == 3_723_004
