import json

import pytest

from app.ai.execution.tool_registry import get_tool_spec, requires_approval
from app.ai.execution.tools import ToolResult
from app.ai.execution import tool_failure
from app.user.plugins.inbuilt.github import chat_tools


@pytest.mark.asyncio
async def test_unrelated_chat_message_does_not_call_github(monkeypatch) -> None:
    monkeypatch.setenv("INDOONE_MODEL_BACKEND", "local")

    async def unused_tool(*_args, **_kwargs):
        raise AssertionError("An unrelated message must not execute a GitHub tool.")

    monkeypatch.setattr(chat_tools, "run_tool_async", unused_tool)

    reply = await chat_tools.handle_github_chat_with_tools(
        "user-123", "Tell me a short story about the moon"
    )

    assert reply is None


def test_github_ai_tools_are_read_only_connector_tools() -> None:
    for name, capability in (
        ("github_list_repositories", "repos.read"),
        ("github_list_assigned_issues", "issues.read"),
        ("github_list_pull_requests", "pull_requests.read"),
    ):
        spec = get_tool_spec(name)
        assert spec is not None
        assert spec.connector_id == "github"
        assert spec.capability == capability
        assert requires_approval(name) is False
