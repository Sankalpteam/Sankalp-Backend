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



@pytest.mark.parametrize(
    ("message", "expected_hint"),
    [
        ("GitHub repo holage en ide", ""),
        ("nanna GitHub repo holage en ide", ""),
        ("Sankalp repo holage en ide", "Sankalp"),
        ("Sankalp repo olage en ide", "Sankalp"),
    ],
)
def test_romanized_kannada_repository_hint_ignores_intent_words(
    message: str, expected_hint: str
) -> None:
    assert chat_tools._repository_hint_from_message(message) == expected_hint


@pytest.mark.parametrize(
    ("message", "expected_hint"),
    [
        ("GitHub repo holage en ide", ""),
        ("nanna GitHub repo holage en ide", ""),
        ("Sankalp repo holage en ide", "Sankalp"),
    ],
)
def test_romanized_kannada_repo_contents_request_uses_github_reader(
    message: str, expected_hint: str
) -> None:
    request = chat_tools._github_action(message, None)
    assert isinstance(request, tuple)
    tool_name, arguments = request
    assert tool_name == "github_list_repository_contents"
    assert arguments["repository_hint"] == expected_hint

@pytest.mark.parametrize(
    ("message", "expected_hint"),
    [
        ("Nanna Sankalp repo holage en ede", "Sankalp"),
        ("Nanna Sankalp repo olage en ide", "Sankalp"),
        ("Sankalp repository holagade en ide", "Sankalp"),
        ("Sankalp repo en ede", "Sankalp"),
    ],
)
def test_romanized_kannada_repository_contents_variants_are_routed(
    message: str, expected_hint: str,
) -> None:
    action = chat_tools._github_action(message, [])
    assert isinstance(action, tuple)
    assert action[0] == "github_list_repository_contents"
    assert action[1]["repository_hint"] == expected_hint


@pytest.mark.parametrize(
    ("message", "expected_hint"),
    [
        ("ನನ್ನ GitHub ರೆಪೊಸಿಟರಿಯ ಒಳಗಿರುವ ಫೈಲ್‌ಗಳ ಪಟ್ಟಿ ತೋರಿಸು", ""),
        ("ನನ್ನ Sankalp ರೆಪೊಸಿಟರಿಯ ಒಳಗಿರುವ ಫೈಲ್‌ಗಳ ಪಟ್ಟಿ ತೋರಿಸು", "Sankalp"),
        ("GitHub Sankalp repository ಒಳಗೆ ಏನೆಲ್ಲಾ ಇದೆ ತೋರಿಸು", "Sankalp"),
        ("ನನ್ನ Sankalp ರೆಪೊಸಿಟರಿಯಲ್ಲಿ ಏನೇನು ಫೈಲ್‌ಗಳಿವೆ", "Sankalp"),
    ],
)
def test_kannada_repository_contents_requests_route_to_github_reader(
    message: str, expected_hint: str,
) -> None:
    action = chat_tools._github_action(message, [])
    assert isinstance(action, tuple)
    assert action[0] == "github_list_repository_contents"
    assert action[1]["repository_hint"] == expected_hint

@pytest.mark.asyncio
async def test_repository_hint_prefers_exact_name_over_substring(monkeypatch) -> None:
    calls = []

    async def fake_run_tool_async(name, payload, **kwargs):
        data = json.loads(payload)
        calls.append((name, data))
        if name == "github_list_repositories":
            return ToolResult(name=name, output=json.dumps({
                "repositories": [
                    {"full_name": "Sankalpteam/Sankalp-Backend", "name": "Sankalp-Backend"},
                    {"full_name": "Sankalpteam/sankalp", "name": "sankalp"},
                ]
            }), safe=True)
        return ToolResult(name=name, output=json.dumps({
            "repository": data.get("repository"), "path": data.get("path", ""),
            "contents": [], "count": 0, "secrets_exposed": False,
        }), safe=True)

    monkeypatch.setattr(chat_tools, "run_tool_async", fake_run_tool_async)
    result = await chat_tools._execute_github_tool(
        "user-123", "github_list_repository_contents",
        {"repository_hint": "Sankalp", "path": ""},
    )

    assert result["ok"] is True
    assert result["result"]["repository"] == "Sankalpteam/sankalp"
    assert any(
        name == "github_list_repository_contents" and data.get("repository") == "Sankalpteam/sankalp"
        for name, data in calls
    )
