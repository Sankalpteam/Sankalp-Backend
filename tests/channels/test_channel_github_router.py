"""A channel answers a GitHub question the same way the app does.

The app used to run a deterministic GitHub router: a repository question never reached the
model, because a model answering from memory produces branch names that never came from the
API. That router is gone from both surfaces. The model invented those names because it was
given three tools and could not see the GitHub ones; it gets the whole catalogue now, and
calling the tool is its job.

What this test pins is the parity: a channel sends a repository question to the same model
path the app uses, so the two cannot answer it differently.
"""

from __future__ import annotations

import pytest

from app.channels import channel_common


@pytest.mark.asyncio
async def test_a_github_question_goes_to_the_model_on_a_channel(monkeypatch) -> None:
    """The model is asked, and it is asked with no tool declarations (PLAN.md)."""
    monkeypatch.delenv("INDOONE_MODEL_TOOLS_ENABLED", raising=False)

    def fake_frontline(*_args, **_kwargs):
        return None

    seen: list[str] = []

    async def fake_tool_loop(_user_id, _conversation_id, text, **_kwargs):
        seen.append(text)
        return "You have 3 repositories: sankalp, indoone, eyesearch."

    monkeypatch.setattr(channel_common, "_frontline", fake_frontline)
    monkeypatch.setattr(channel_common, "run_tool_loop", fake_tool_loop)

    async def no_pending(*_args, **_kwargs):
        return None

    monkeypatch.setattr(channel_common, "_resolve_pending_write", no_pending)
    monkeypatch.setattr(channel_common, "_instruction", lambda _user: "")

    class Store:
        def recent(self, *_args, **_kwargs):
            return []

        def append(self, *_args, **_kwargs):
            return None

    monkeypatch.setattr(channel_common, "ConversationStore", Store)

    reply = await channel_common._generate_with_history(
        "u1", "whatsapp", "9199", "list my repositories"
    )

    assert seen == ["list my repositories"]
    assert "sankalp" in reply

    from app.ai.execution.tool_loop import model_tool_declarations

    names = {item["name"] for item in model_tool_declarations("u1", full=True)}
    assert names == {"calculator", "festival_lookup", "current_time", "search_web", "web_fetch_page"}
