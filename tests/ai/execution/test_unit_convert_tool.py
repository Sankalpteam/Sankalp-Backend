"""unit_convert: length, weight, temperature.

The tool is local and key-free, so it is a core tool: offered with the plugin switch
off, on every surface, and in voice.
"""

from __future__ import annotations

import json

import pytest

from app.tools.units import convert


def test_unit_convert_length() -> None:
    result = json.loads(convert("100", "cm", "m", "length"))
    assert result["result"] == 1.0


def test_unit_convert_weight() -> None:
    result = json.loads(convert("1000", "g", "kg", "weight"))
    assert result["result"] == 1.0


def test_unit_convert_temperature() -> None:
    result = json.loads(convert("0", "c", "f", "temperature"))
    assert result["result"] == 32.0


def test_unit_convert_invalid_category_raises() -> None:
    with pytest.raises(ValueError, match="unknown category"):
        convert("1", "m", "km", "volume")


def test_unit_convert_invalid_unit_raises() -> None:
    with pytest.raises(ValueError, match="unknown unit"):
        convert("1", "m", "mile", "length")
