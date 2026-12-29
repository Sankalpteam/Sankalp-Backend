"""Unit conversions: length, weight, temperature."""
from __future__ import annotations
import json

CONVERSIONS = {
    "length": {
        "mm": lambda v: v / 10,
        "cm": lambda v: v,
        "m": lambda v: v * 100,
        "km": lambda v: v * 1_000_000,
    },
    "weight": {
        "mg": lambda v: v / 1_000,
        "g": lambda v: v,
        "kg": lambda v: v * 1_000,
    },
    "temperature": {
        "c": lambda v: v,
        "f": lambda v: v * 9 / 5 + 32,
        "k": lambda v: v + 273.15,
    },
}


def convert(value, from_unit, to_unit, category):
    if category not in CONVERSIONS:
        raise ValueError("unknown category")
    if from_unit not in CONVERSIONS[category] or to_unit not in CONVERSIONS[category]:
        raise ValueError("unknown unit")
    result = CONVERSIONS[category][to_unit](CONVERSIONS[category][from_unit](value))
    return json.dumps({"result": round(result, 2)}, sort_keys=True)
