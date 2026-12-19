"""One reading of a message, shared by the three zero-token routers.

The routers each grew their own patterns, and each one missed a different phrasing - the
same noun with a postposition from another language. These tests hold the normaliser and
the three paths that now use it: a phrasing variation must reach the tool, and a request
that needs judgement must not.
"""

from __future__ import annotations

import asyncio

import pytest

from app.ai.execution import conversation_digest
from app.ai.execution.intent_normalizer import normalize
from app.user.plugins.inbuilt.email import email_tools
from app.user.plugins.inbuilt.github import chat_tools

REPO_LIST = """Most recently updated accessible GitHub repositories:
1. indoone
https://github.com/indooneteam/indoone

2. Indoone-Backend
https://github.com/indooneteam/Indoone-Backend"""

HISTORY = [("user", "list my repos"), ("assistant", REPO_LIST)]


@pytest.mark.parametrize(
    "message",
    [
        "1 alli",
        "1 ralli",
        "1 ge",
        "1 nalli",
        "branches in 1",
        "1 ralli branch list",
    ],
)
def test_an_ordinal_survives_its_postposition(message: str) -> None:
    assert normalize(message).ordinal == 1


@pytest.mark.parametrize(
    ("message", "resource", "ordinal"),
    [
        ("repo 2 pr galu", "pull_requests", 2),
        ("2 ralli branches", "branches", 2),
        ("commits helu", "commits", None),
        ("branch galu torisu", "branches", None),
        ("show commits for 2", "commits", 2),
        ("issues nodu", "issues", None),
        ("3 nalli files", "files", 3),
    ],
)
def test_the_resource_and_the_ordinal_are_read_together(
    message: str, resource: str, ordinal: int | None
) -> None:
    parsed = normalize(message)

    assert parsed.sub_resource == resource
    assert parsed.ordinal == ordinal


@pytest.mark.parametrize("message", ["create a branch", "merge pr 4", "delete the file"])
def test_a_write_verb_is_marked_as_one(message: str) -> None:
    assert normalize(message).is_write is True


@pytest.mark.parametrize(
    "message",
    [
        "write a poem about branches",
        "explain why the build fails",
        "summarise this article",
        "translate this to Hindi",
    ],
)
def test_work_that_needs_judgement_is_marked_leave_alone(message: str) -> None:
    assert normalize(message).leave_alone is True


@pytest.mark.parametrize(
