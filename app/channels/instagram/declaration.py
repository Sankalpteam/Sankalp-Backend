"""One Instagram tool with an action, instead of three with names.

Three tools for one connector - profile, media list, one media item - and 163 tokens on every
round for a thing the user asks about in one sentence. They are one tool now.

Same shape as github_tool and email_tool: the three handlers are untouched and still resolve by
name, and expand() maps the action back to them.
"""
from __future__ import annotations

from typing import Any

ACTIONS: dict[str, str] = {
    "get_profile": "instagram_get_profile",
    "list_media": "instagram_list_media",
    "get_media_details": "instagram_get_media_details",
}

REQUIRED: dict[str, tuple[str, ...]] = {
    "get_media_details": ("media_id",),
}

TOOL_NAME = "instagram"


# Arguments that must be whole numbers. A model sends "many" as often as 20, and without this the
# string reaches int() inside the handler, where the failure is caught by the same code that
# reports a transport problem - so a typo comes back as "the service is not responding".
NUMERIC: tuple[str, ...] = ('limit', 'per_page')


class BadArgument(ValueError):
    """An argument that is present but cannot be used."""


class UnknownAction(ValueError):
    """An action outside the enum. Raised rather than guessed at."""


class MissingArguments(ValueError):
    """An action that cannot run without something the model did not supply."""

    def __init__(self, action: str, missing: list[str]) -> None:
        self.action = action
        self.missing = tuple(missing)
        super().__init__(
            f"instagram {action} needs {', '.join(missing)}. "
            f"Ask the user for {'them' if len(missing) > 1 else 'it'}, or supply it and try again."
        )


def declaration(parameters: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": TOOL_NAME,
        "description": (
            "Read an Instagram account: profile, media list, one media item's details. "
            "Pick the action first."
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
            f"Unknown Instagram action {action!r}. Use one of: {', '.join(sorted(ACTIONS))}."
        )

    rest = {key: value for key, value in (arguments or {}).items() if key != "action"}
    for name in NUMERIC:
        value = rest.get(name)
        if value in (None, ""):
            continue
        try:
            rest[name] = int(value)
        except (TypeError, ValueError):
            raise BadArgument(
                f"{TOOL_NAME} {action}: {name} has to be a whole number, and {value!r} is not one."
            ) from None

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
