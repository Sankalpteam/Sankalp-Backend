"""A missing key is not a regression."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "eval" / "live_tool_selection.py"


def test_no_key_skips_instead_of_failing(monkeypatch) -> None:
    """It returned 1, so every CI run without the secret went red for a reason unrelated to the code.

    A gate that cries wolf is a gate people learn to ignore, which is worse than not having one.
    """
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    result = subprocess.run(
        [sys.executable, str(SCRIPT)], capture_output=True, text=True, cwd=str(SCRIPT.parents[2])
    )

    assert result.returncode == 0, result.stderr
    assert "skipped" in result.stderr.lower()
    assert "GEMINI_API_KEY" in result.stderr
