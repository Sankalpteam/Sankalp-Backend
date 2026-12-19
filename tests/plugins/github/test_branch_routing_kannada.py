"""The tool instruction forbids a branch name the model was not given.

A fabricated branch reads exactly like a real one, which is the most damaging failure this plugin can
produce: the person acts on a name that never existed. The routing tests that used to live here tested a
keyword router that no longer decides anything; the model chooses the tool, and this is what is left to
hold.
"""

from __future__ import annotations

from app.ai.gateway.ai_rules import TOOL_SYSTEM_INSTRUCTION


def test_the_instruction_forbids_invented_names() -> None:
    assert "Never invent a branch" in TOOL_SYSTEM_INSTRUCTION
