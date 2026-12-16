"""The models this deployment will actually answer with.

Read from the same configuration the gateway reads, so the list is what is running rather than a
catalogue someone typed into a page and forgot to update when the model changed.
"""
from __future__ import annotations

import os
from typing import Any

_DEFAULT_MODEL = "gemma-4-26b-a4b-it"
_DEFAULT_TOOL_MODEL = ""


def catalogue() -> list[dict[str, Any]]:
    """The text model, and the tool model when it is set to something else."""
    text = os.getenv("GEMINI_MODEL", _DEFAULT_MODEL).strip() or _DEFAULT_MODEL
    tools = os.getenv("GEMINI_TOOL_MODEL", _DEFAULT_TOOL_MODEL).strip()

    models: list[dict[str, Any]] = [
        {
            "alias": "sankalp-text",
            "model": text,
            "text": f"{text} — every reply, and tool selection",
            "cls": "text",
            "default": True,
        }
    ]

    if tools and tools != text:
        models.append(
            {
                "alias": "sankalp-tools",
                "model": tools,
                "text": f"{tools} — tool calls only",
                "cls": "tools",
                "default": False,
            }
        )

    return models
