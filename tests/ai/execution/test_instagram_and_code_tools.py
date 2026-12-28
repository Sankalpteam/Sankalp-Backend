"""Instagram and the code tools, one tool each with an action."""

from __future__ import annotations

import pytest

from app.channels.instagram import declaration as instagram_tool
from app.user.plugins.inbuilt.emails import declaration as email_tool
from app.tools.coding import declaration as code_tool
from app.ai.execution.tool_loop import model_tool_declarations
from app.ai.execution.tool_registry import TOOL_SPECS


@pytest.fixture(autouse=True)
def _model_tools_enabled(monkeypatch):
    """These tests cover the tool plumbing, which is opt-in since PLAN.md."""
    monkeypatch.setenv("INDOONE_MODEL_TOOLS_ENABLED", "true")


def test_each_app_is_one_tool() -> None:
    names = {d["name"] for d in model_tool_declarations("", full=True)}

    assert {"instagram", "code"} <= names
    assert not {n for n in names if n.startswith(("instagram_", "code_"))}


def test_the_handlers_are_still_there_but_hidden() -> None:
    by_name = {spec.name: spec for spec in TOOL_SPECS}

    for module in (instagram_tool, code_tool):
        for internal in module.ACTIONS.values():
            assert internal in by_name
            assert by_name[internal].model_facing is False


@pytest.mark.parametrize("module", [instagram_tool, code_tool])
def test_every_action_maps_to_a_real_handler(module) -> None:
    known = {spec.name for spec in TOOL_SPECS}
    assert set(module.ACTIONS.values()) <= known


@pytest.mark.parametrize("module", [instagram_tool, code_tool])
def test_a_missing_argument_says_which_one(module) -> None:
    action = next(a for a, needed in module.REQUIRED.items() if needed)
    with pytest.raises(module.MissingArguments) as caught:
        module.expand({"action": action})

    assert caught.value.missing
    assert caught.value.missing[0] in str(caught.value)


def test_the_capability_words_are_searchable() -> None:
    """A collapsed tool has no per-capability name, so the action words have to count.

    "branch eshtu ide" used to match the name github_list_branches. With one tool it matched
    nothing, and a Kannada speaker asking about branches got no GitHub tool at all.
    """
    from app.ai.execution.tool_search import search_tool_names

    for query, expected in (
        ("branch eshtu ide", "github"),
        ("repo branches torsu", "github"),
        ("read an email", "email"),
        ("analyse code", "code"),
    ):
        assert expected in search_tool_names(query, limit=5), query


def test_the_system_prompt_names_no_tool_that_does_not_exist() -> None:
    """It told the model to use github_list_branches, github_create_branch and
    github_delete_branch - none of which the model can see any more.

    A prompt that names a tool the catalogue does not offer is the model's cue to call something
    and get UNKNOWN_TOOL, or to say it has no access to a capability the product does.
    """
    import re

    from app.ai.execution.tool_loop import model_tool_declarations
    from app.ai.gateway.ai_rules import ANSWER_SYSTEM_INSTRUCTION

    offered = {d["name"] for d in model_tool_declarations("", full=True)}
    # every snake_case word in the prompt that looks like a tool name
    mentioned = set(re.findall(r"\b(?:github|email|code|instagram|find|search|sandbox)_[a-z_]+\b",
                               ANSWER_SYSTEM_INSTRUCTION))

    stale = sorted(mentioned - offered)
    assert stale == [], f"the prompt names tools that are not offered: {stale}"


@pytest.mark.parametrize(
    "module, action, argument",
    [
        (instagram_tool, "list_media", {"limit": "abc"}),
        (email_tool, "list_recent", {"limit": "many"}),
    ],
)
def test_a_bad_number_is_named_not_blamed_on_the_service(module, action, argument) -> None:
    """The same bug GitHub had, in the other two collapsed tools.

    Without this the string reaches int() inside the handler, and that failure is caught by the
    code that reports a transport problem - so a typo comes back as "the service is not responding".
    """
    with pytest.raises(module.BadArgument) as caught:
        module.expand({"action": action, **argument})

    message = str(caught.value)
    assert "whole number" in message
    assert "{" not in message and "}" not in message
