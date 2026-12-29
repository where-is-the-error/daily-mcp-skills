"""실측 도구 — corpus_probe · crosscheck 는 CLI 로 동작하고 저장소 파일을 안 바꾼다."""

from __future__ import annotations

import subprocess
import sys

from helpers import ROOT


def test_tools_help():
    for script in ("corpus_probe.py", "crosscheck.py"):
        result = subprocess.run([sys.executable, str(ROOT / "tools" / script), "--help"],
                                capture_output=True, text=True, timeout=60)
        assert result.returncode == 0, result.stderr
        assert "usage" in result.stdout.lower()


def test_tools_expose_pure_helpers():
    sys.path.insert(0, str(ROOT / "tools"))
    import corpus_probe
    import crosscheck
    assert hasattr(corpus_probe, "main")
    assert hasattr(crosscheck, "main")
    assert hasattr(crosscheck, "model_counts")
    assert callable(crosscheck.classify_pair)
