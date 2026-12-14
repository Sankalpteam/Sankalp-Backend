"""One email tool with an action, instead of eleven with names.

Same shape as github_tool, for the same reason. Eleven `*_email*` tools meant eleven near-identical
names for one thing - the user's mail - and 1,586 tokens on every round of every message. They are
one tool now, with an action naming what to do.

The eleven handlers are untouched and still resolve by name: the approval rules, the pending-action
state machine and every test that asserts which handler ran all key off them. This module maps the
action back, and the dispatcher is the only place the two shapes meet.

Two things the collapse must not lose, and both are in here rather than left to the schema:

* the per-action requirements - `to`, `subject` and `body` for a send, only `query` for a search -
  because one JSON schema cannot say "required here, optional there";
* the write boundary. Sending and deleting are not reads, and a model that proposes one must be
  held. That rule is already enforced by the handlers; what matters here is that the action maps
  to the right handler so the rule is reached.
"""
from __future__ import annotations

from typing import Any

# action -> the internal tool it runs.
ACTIONS: dict[str, str] = {
    "list_recent": "list_recent_emails",
    "count_inbox": "count_inbox_emails",
    "search": "search_emails",
    "read": "read_email",
    "reply": "prepare_email_reply",
    "list_drafts": "list_email_drafts",
    "create_draft": "create_email_draft",
    "update_draft": "update_email_draft",
    "send": "prepare_email_to_send",
    "delete": "prepare_email_deletion",
    "delete_draft": "prepare_email_draft_deletion",
}

# What each action cannot run without.
REQUIRED: dict[str, tuple[str, ...]] = {
    "search": ("query",),
    "reply": ("query", "body"),
    "create_draft": ("body",),
    "update_draft": ("query", "instructions"),
    "send": ("to", "subject", "body"),
    "delete": ("query",),
    "delete_draft": ("query",),
}

# The actions that change something. Sending, deleting and drafting are not reads.
WRITE_ACTIONS = frozenset({"reply", "create_draft", "update_draft", "send", "delete", "delete_draft"})

TOOL_NAME = "email"


# Arguments that must be whole numbers. A model sends "many" as often as 20, and without this the
# string reaches int() inside the handler, where the failure is caught by the same code that
# reports a transport problem - so a typo comes back as "the service is not responding".
NUMERIC: tuple[str, ...] = ('limit',)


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
            f"email {action} needs {', '.join(missing)}. "
            f"Ask the user for {'them' if len(missing) > 1 else 'it'}, or supply it and try again."
        )


def declaration(parameters: dict[str, Any]) -> dict[str, Any]:
    """The one email declaration, built from the union the eleven handlers read."""
    return {
        "name": TOOL_NAME,
        "description": (
            "Read or change the user's email: recent messages, unread count, search, read one, "
            "reply, drafts, send, delete. Pick the action first. Anything that sends, deletes or "
            "drafts is held for the user's approval before it runs."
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
    """`email` + action -> the internal tool name and its arguments."""
    action = str((arguments or {}).get("action") or "").strip().casefold()
    if action not in ACTIONS:
        raise UnknownAction(
            f"Unknown email action {action!r}. Use one of: {', '.join(sorted(ACTIONS))}."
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
