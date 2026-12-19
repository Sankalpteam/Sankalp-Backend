"""Typing "2" after a numbered list works.

A branch list came back numbered and the next request said "create a branch in 2". The
router demanded `owner/name`, refused, and the user had to retype a name they had just
been shown. This is the resolver that reads the previous answer and makes the selection
mean what the user meant.

It resolves a value that IS a selection. It never guesses a verb, and it never picks
between two matches - that would be a guess dressed up as an answer.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from app.ai.execution.reference_resolution import (
    parse_numbered_items,
    resolve_from_history,
)
from app.user.plugins.inbuilt.github import chat_tools

BRANCH_LIST = """Branches in indooneteam/indoone (3 returned):
1. main · a1b2c3d4e5 · protected
2. develop · b2c3d4e5f6
3. terminal · c3d4e5f6a7"""

REPO_LIST = """Most recently updated accessible GitHub repositories:
1. indoone
https://github.com/indooneteam/indoone

2. Indoone-Backend
https://github.com/indooneteam/Indoone-Backend

3. site
https://github.com/other-org/site"""


def test_items_are_read_without_their_annotations() -> None:
    assert parse_numbered_items(BRANCH_LIST) == ["main", "develop", "terminal"]
    assert parse_numbered_items(REPO_LIST) == [
        "indooneteam/indoone",
        "indooneteam/Indoone-Backend",
        "other-org/site",
    ]


