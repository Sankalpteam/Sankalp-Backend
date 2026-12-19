from __future__ import annotations

import json

import pytest

from app.tools.coding.sandbox_request import build_sandbox_request, sandbox_execution_tool
from app.ai.agents.agent import build_agent_steps, execute_agent


def test_sandbox_request_is_disabled_by_default() -> None:
    result = build_sandbox_request("python", "print(1)")
    assert result["execution"] == "disabled"
    assert result["timeout_seconds"] == 5
    assert result["max_output_bytes"] == 16_384
    assert result["max_memory_mb"] == 128


def test_sandbox_rejects_invalid_language_and_empty_code() -> None:
    with pytest.raises(ValueError, match="I can run Python"):
        build_sandbox_request("brainfuck", "++")
    with pytest.raises(ValueError, match="must not be empty"):
        build_sandbox_request("python", "   ")


def test_sandbox_tool_runs_rather_than_describing(monkeypatch) -> None:
    """It used to return a description of what would be run.

    A tool named sandbox_execution that never executes is worse than no tool: the model asks it to
    run code, gets a JSON echo, and the AST whitelist and CPU limit are never reached.
    """
    monkeypatch.setenv("INDOONE_CHAT_SANDBOX_ENABLED", "true")

    payload = json.dumps({"language": "python", "code": "print('hello')"})
    result = json.loads(sandbox_execution_tool(payload))

    assert "execution" not in result, result
    assert "hello" in json.dumps(result)


def test_another_language_says_there_is_no_runner() -> None:
    """Rather than returning a request object that looks like a result."""
    result = json.loads(sandbox_execution_tool(json.dumps({"language": "rust", "code": "fn main(){}"})))

    assert "no runner" in result["error"]


def test_agent_requires_approval_for_sandbox_execution() -> None:
    steps = build_agent_steps("run code: print('hello')")
    assert len(steps) == 1
    assert steps[0].tool == "sandbox_execution"
    assert steps[0].requires_approval is True


def test_agent_blocks_sandbox_without_approval() -> None:
    execution = execute_agent("run code: {\"language\": \"python\", \"code\": \"print(1)\"}")
    assert execution.results == ()
    assert len(execution.blocked_steps) == 1
    assert execution.blocked_steps[0].tool == "sandbox_execution"
