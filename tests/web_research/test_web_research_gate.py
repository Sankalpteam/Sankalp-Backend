"""A request for web research must reach the search tool.

Reported: asking for web research returned a different answer. The tool was working - a
live query returned current results - but search_web was no longer always-on, and the model
had to call find_tools before it could see the tool. It often did not, so an explicit
request for research was answered from training memory.

The gate removes that dependency: when the message asks for research or names the web, the
declaration is there from the first round.
"""

from __future__ import annotations

import pytest

from app.ai.execution.tool_loop import model_tool_declarations
from app.tools.web_research.tools import wants_web_research


def _names(declarations: list[dict]) -> list[str]:
    return [str(item.get("name")) for item in declarations]


@pytest.mark.parametrize(
    "message",
    [
        "web research maadu",
        "web research",
        "search the web for Karnataka Rajyotsava",
        "internet alli huduku",
        "ಜಾಲದಲ್ಲಿ ಹುಡುಕು",
        "latest news about bengaluru",
        "research madi",
        "google it",
    ],
)
def test_a_research_request_is_recognised(message: str) -> None:
    assert wants_web_research(message) is True


@pytest.mark.parametrize(
    "message",
    [
        "hi",
        "",
        "search my emails",
        "search the repository",
        "unread emails",
        "1 ralli",
        "check the text",
        "what did we discuss",
    ],
)
def test_another_place_is_not_the_web(message: str) -> None:
    assert wants_web_research(message) is False


def test_search_web_is_always_offered() -> None:
    """It used to depend on a keyword gate over the message.

    wants_web_research still answers "does this look like a research request", and the festival
    and research fast paths that used it are gone. The model sees search_web on every turn and
    decides for itself - which is the point: a Kannada request phrased in words the list does
    not know reached no search tool at all.
    """
    names = _names(model_tool_declarations(""))

    assert "search_web" in names
    # find_tools is hidden: with every tool offered on every round it could only return what the
    # model already had, at the cost of 114 tokens and an extra round.
    assert "find_tools" not in names
    assert len(names) > 8, "the model sees the catalogue, not a handful"
