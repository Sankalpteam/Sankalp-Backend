"""Financial calculations: simple and compound interest."""
from __future__ import annotations
import json


def calculate(principal, rate_percent, years, compound=False):
    """Calculate the total amount and interest earned.
    principal: the initial amount.
    rate_percent: annual interest rate as a percent.
    years: number of years.
    compound: if True, use compound interest; otherwise simple interest.
    """
    principal = float(principal)
    rate = float(rate_percent)
    years = float(years)
    if principal < 0:
        raise ValueError("principal must be non-negative")
    if rate_percent < 0:
        raise ValueError("rate_percent must be non-negative")
    if years < 0:
        raise ValueError("years must be non-negative")
    if not isinstance(compound, bool):
        raise ValueError("compound must be a boolean")
    if compound:
        total = principal * ((1 + rate / 100) ** years)
    else:
        total = principal * (1 + rate * years / 100)
    interest = total - principal
    return json.dumps(
        {
            "result": round(total, 2),
            "principal": principal,
            "rate_percent": rate,
            "years": years,
            "compound": compound,
            "total_amount": round(total, 2),
            "interest_earned": round(interest, 2),
        },
        sort_keys=True,
    )
