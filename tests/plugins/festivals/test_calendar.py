"""Festival calendar: core tool offered on every surface.

The festival_lookup tool is local and key-free, so it is a core tool.
"""

from __future__ import annotations

import pytest

from app.tools.festivals import lookup_festival


def test_festival_lookup_returns_a_festival() -> None:
    result = lookup_festival("Diwali", 2026)
    assert "Diwali" in result


def test_festival_lookup_unknown_raises() -> None:
    with pytest.raises(ValueError, match="unknown"):
        lookup_festival("Xyz", 2026)
