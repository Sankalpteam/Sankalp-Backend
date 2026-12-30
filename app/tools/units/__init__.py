"""Unit conversions: length, weight, temperature."""
from __future__ import annotations
import json

# One base per category: centimetres for length, grams for weight. Temperature is not a factor,
# so it is handled on its own below.
CONVERSIONS = {
    "length": {"mm": 0.1, "cm": 1.0, "m": 100.0, "km": 100000.0},
    "weight": {"mg": 0.001, "g": 1.0, "kg": 1000.0},
    "temperature": {"c": 1.0, "f": 1.0, "k": 1.0},
}


def convert(value, from_unit, to_unit, category):
    if category not in CONVERSIONS:
        raise ValueError("unknown category")
    if from_unit not in CONVERSIONS[category] or to_unit not in CONVERSIONS[category]:
        raise ValueError("unknown unit")
    value = float(value)

    if category == "temperature":
        celsius = {"c": value, "f": (value - 32) * 5 / 9, "k": value - 273.15}[from_unit]
        result = {"c": celsius, "f": celsius * 9 / 5 + 32, "k": celsius + 273.15}[to_unit]
    else:
        result = value * CONVERSIONS[category][from_unit] / CONVERSIONS[category][to_unit]

    return json.dumps({"result": round(result, 2)}, sort_keys=True)
