"""패턴 묶음 읽기 — txt · json · python · 폴더."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from regex_guard import model  # noqa: E402

from conftest import AFTER, BEFORE  # noqa: E402


def write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_txt_name_and_pattern(tmp_path):
    path = write(tmp_path, "a.txt", "email = /^[a-z]+@[a-z]+$/\n")
    ruleset = model.load(path)
    assert len(ruleset) == 1
    assert ruleset.units[0].name == "email"
    assert ruleset.units[0].pattern == "^[a-z]+@[a-z]+$"


def test_txt_flags_after_slash(tmp_path):
    path = write(tmp_path, "a.txt", "x = /abc/im\n")
    unit = model.load(path).units[0]
    assert unit.flag_letters() == "im"
    assert unit.flags & re.IGNORECASE


def test_txt_bare_pattern(tmp_path):
    path = write(tmp_path, "a.txt", "^[0-9]+$\n")
    unit = model.load(path).units[0]
    assert unit.pattern == "^[0-9]+$"
    assert unit.name == "^[0-9]+$"


def test_txt_where_directive(tmp_path):
    path = write(tmp_path, "a.txt", "@where fullmatch\nport = [0-9]{1,5}\n")
    assert model.load(path).units[0].where == "fullmatch"


def test_txt_where_directive_persists(tmp_path):
    path = write(tmp_path, "a.txt", "@where match\na = x\nb = y\n")
    assert [unit.where for unit in model.load(path).units] == ["match", "match"]


def test_txt_comments_and_blank_lines(tmp_path):
    path = write(tmp_path, "a.txt", "# 주석\n\n// 다른 주석\nx = a\n")
    assert len(model.load(path)) == 1


def test_txt_colon_form(tmp_path):
    path = write(tmp_path, "a.txt", "slug: [a-z-]+\n")
    unit = model.load(path).units[0]
    assert unit.name == "slug" and unit.pattern == "[a-z-]+"


def test_txt_source_has_line_number(tmp_path):
    path = write(tmp_path, "a.txt", "\n\nx = a\n")
    assert model.load(path).units[0].source == "a.txt:3"


def test_json_form(tmp_path):
    data = {"name": "api", "patterns": [
        {"name": "id", "pattern": "[0-9]+", "flags": "i", "where": "fullmatch"},
    ]}
    path = write(tmp_path, "a.json", json.dumps(data))
    ruleset = model.load(path)
    assert ruleset.name == "api"
    unit = ruleset.units[0]
    assert unit.flags & re.IGNORECASE and unit.where == "fullmatch"


def test_json_list_form(tmp_path):
    path = write(tmp_path, "a.json", json.dumps([{"pattern": "a+"}]))
    assert len(model.load(path)) == 1


def test_json_integer_flags(tmp_path):
    path = write(tmp_path, "a.json",
                 json.dumps([{"pattern": "a", "flags": int(re.MULTILINE)}]))
    assert model.load(path).units[0].flags & re.MULTILINE


def test_python_extracts_calls(tmp_path):
    source = (
        "import re\n"
        "def check(x):\n"
        "    return re.fullmatch(r'[0-9]{4}', x)\n"
        "PATTERN = re.compile(r'^[a-z]+$', re.IGNORECASE)\n"
        "def find(text):\n"
        "    return re.findall(r'\\d+', text)\n"
    )
    path = write(tmp_path, "mod.py", source)
    units = model.load(path).units
    assert len(units) == 3
    wheres = sorted(unit.where for unit in units)
    assert wheres == ["compile", "findall", "fullmatch"]
    compiled = next(unit for unit in units if unit.where == "compile")
    assert compiled.flags & re.IGNORECASE


def test_python_names_use_function(tmp_path):
    path = write(tmp_path, "mod.py", "def validate(x):\n    return re.match('a', x)\n")
    assert model.load(path).units[0].name.startswith("validate#")


def test_python_skips_non_literals(tmp_path):
    path = write(tmp_path, "m.py", "import re\nre.compile(pattern)\nre.compile('a' + 'b')\n")
    assert len(model.load(path)) == 0


def test_python_none_coverage_of_other_calls(tmp_path):
    path = write(tmp_path, "m.py", "import re\nre.sub('a', 'b', text)\n")
    assert model.load(path).units[0].where == "sub"


def test_directory_load(tmp_path):
    (tmp_path / "sub").mkdir()
    write(tmp_path, "a.txt", "x = a\n")
    write(tmp_path / "sub", "b.json", json.dumps([{"pattern": "b"}]))
    ruleset = model.load(tmp_path)
    assert {unit.pattern for unit in ruleset.units} == {"a", "b"}


def test_ruleset_get():
    ruleset = model.load(BEFORE)
    assert ruleset.get("email") is not None
    assert ruleset.get("없는이름") is None


def test_examples_have_eleven_patterns():
    assert len(model.load(BEFORE)) == 11
    assert len(model.load(AFTER)) == 11


def test_example_names_match_between_before_and_after():
    before = {unit.name for unit in model.load(BEFORE).units}
    after = {unit.name for unit in model.load(AFTER).units}
    assert before == after


def test_unit_flag_letters():
    unit = model.PatternUnit("x", "a", flags=re.IGNORECASE | re.DOTALL)
    assert unit.flag_letters() == "is"


def test_load_missing_path_raises():
    import pytest
    with pytest.raises(FileNotFoundError):
        model.load("/nonexistent/patterns.txt")
