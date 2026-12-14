"""One code tool with an action, instead of three with names.

Analysis, fix suggestions and a transform are three questions about the same input - a snippet and
its language - and they were three tools and 361 tokens on every round. One tool now, with an
action.

The three handlers are untouched and still resolve by name.
"""
from __future__ import annotations

from typing import Any

ACTIONS: dict[str, str] = {
    "analyse": "code_analysis",
    "suggest_fixes": "code_fix_suggestions",
    "transform": "code_transform",
}

REQUIRED: dict[str, tuple[str, ...]] = {
    "analyse": ("language", "code"),
    "suggest_fixes": ("language", "code"),
    "transform": ("language", "code", "operation"),
}

TOOL_NAME = "code"


class UnknownAction(ValueError):
    """An action outside the enum. Raised rather than guessed at."""


class MissingArguments(ValueError):
    """An action that cannot run without something the model did not supply."""

    def __init__(self, action: str, missing: list[str]) -> None:
        self.action = action
        self.missing = tuple(missing)
        super().__init__(
            f"code {action} needs {', '.join(missing)}. "
            f"Ask the user for {'them' if len(missing) > 1 else 'it'}, or supply it and try again."
        )


def declaration(parameters: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": TOOL_NAME,
        "description": (
            "Read or change a code snippet: analyse it, suggest fixes, or transform it "
            "(format, rename, add types). Pick the action first."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "enum": list(ACTIONS),
                    "description": "What to do: " + ", ".join(ACTIONS) + ".",
                },
                **parameters,
            },
            "required": ["action"],
        },
    }


def expand(arguments: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    action = str((arguments or {}).get("action") or "").strip().casefold()
    if action not in ACTIONS:
        raise UnknownAction(
            f"Unknown code action {action!r}. Use one of: {', '.join(sorted(ACTIONS))}."
        )

    rest = {key: value for key, value in (arguments or {}).items() if key != "action"}
    # A string argument has to be a string. A list where a repository name belongs reached the
    # URL builder and came back as a transport failure, which blamed GitHub for the model's shape.
    for key, value in list(rest.items()):
        if isinstance(value, (list, dict, tuple, set)):
            raise BadArgument(
                f"{TOOL_NAME} {action}: {key} has to be a single value, and that is a "
                f"{type(value).__name__}."
            )

    # A string argument has to be a string. A list where a repository name belongs reached the URL
    # builder and came back as a transport failure, which blamed the service for the model's shape.
    for key, value in list(rest.items()):
        if isinstance(value, (list, dict, tuple, set)):
            raise BadArgument(
                f"{TOOL_NAME} {action}: {key} has to be a single value, and that is a "
                f"{type(value).__name__}."
            )

    # A required string that is only spaces is not supplied.
    for key, value in list(rest.items()):
        if isinstance(value, str):
            rest[key] = value.strip()

    missing = [name for name in REQUIRED.get(action, ()) if rest.get(name) in (None, "", [])]
    if missing:
        raise MissingArguments(action, missing)
    return ACTIONS[action], rest
