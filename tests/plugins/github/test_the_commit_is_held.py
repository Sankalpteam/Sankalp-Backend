"""A model-proposed commit waits for the user; an explicitly requested one does not."""

from __future__ import annotations

import pytest

from app.user.plugins.inbuilt.github import chat_tools


@pytest.mark.asyncio
async def test_a_commit_the_model_proposed_is_held(monkeypatch) -> None:
    """It used to be held only on a protected branch.

    A commit to a feature branch ran unconfirmed - and a feature branch is where a
    model-proposed change is most likely to land.
    """
    monkeypatch.setattr(
        "app.user.plugins.inbuilt.github.branch_protection.protected_branch_reason", _no_protection
    )

    result = await chat_tools._execute_github_tool(
        "u1",
        "github_update_repository_file",
        {"repository": "o/r", "path": "a.py", "content": "x = 1", "message": "update"},
        message="can you tidy up the code a bit",
    )

    assert result.get("ok") is False
    assert result.get("code") in {"APPROVAL_REQUIRED", "APPROVAL_UNAVAILABLE"}


@pytest.mark.asyncio
async def test_a_commit_the_user_asked_for_runs(monkeypatch) -> None:
    """The point of the rule: asking in your own words is not friction."""
    ran = {}

    async def fake_run(name, payload, **kwargs):
        ran["name"] = name
        from app.ai.execution.tools import ToolResult

        return ToolResult(name=name, output='{"committed": true}', safe=True)

    monkeypatch.setattr(chat_tools, "run_tool_async", fake_run)
    monkeypatch.setattr(
        "app.user.plugins.inbuilt.github.branch_protection.protected_branch_reason", _no_protection
    )

    result = await chat_tools._execute_github_tool(
        "u1",
        "github_update_repository_file",
        {"repository": "o/r", "path": "a.py", "content": "x = 1", "message": "update"},
        message="commit that file change",
    )

    assert ran.get("name") == "github_update_repository_file"
    assert result.get("ok") is True


async def _no_protection(*_args, **_kwargs):
    return ""
