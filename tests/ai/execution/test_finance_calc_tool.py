"""finance_calc: simple and compound interest.

The tool is local and key-free, so it is a core tool: offered with the plugin switch
off, on every surface, and in voice.
"""

from __future__ import annotations

import json

import pytest

from app.tools.finance_calc import calculate


def test_finance_calc_simple_interest() -> None:
    result = json.loads(calculate("1000", "5", "2"))
    assert result["result"] == 1100.0


def test_finance_calc_compound_interest() -> None:
    result = json.loads(calculate("1000", "5", "2", compound=True))
    assert result["result"] == 1102.5


def test_finance_calc_invalid_principal_raises() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        calculate("-100", "5", "1")


def test_finance_calc_invalid_rate_raises() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        calculate("100", "-5", "1")


def test_finance_calc_invalid_years_raises() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        calculate("100", "5", "-1")


def test_finance_calc_invalid_compound_type_raises() -> None:
    with pytest.raises(ValueError, match="boolean"):
        calculate("100", "5", "1", compound="yes")
