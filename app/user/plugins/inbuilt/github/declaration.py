"""One GitHub tool with an action, instead of seventeen with names.

The catalogue carried seventeen `github_*` tools. To the model that is seventeen near-identical
names to choose between when the user said one thing - "look at my repo" - and it is 2,122 tokens
on every round of every message.

They are one tool now: `github`, with an `action` field naming what to do. The seventeen handlers
are untouched; this module maps the action back to the internal name, so every existing executor,
approval rule and test keeps working exactly as it did.

Why an action and not fewer capabilities: the capabilities are real and all of them are useful. What
was wrong was exposing each as its own tool. OpenAI and Anthropic both say the same thing - a
coarse tool with a discriminating parameter is easier to choose than a long list of narrow ones.

The schema is one line per action rather than a paragraph per tool, which is most of the saving.
"""
from __future__ import annotations

from typing import Any

# action -> the internal tool it runs. The internal names are unchanged on purpose: this is a
# presentation change, and a rename would have touched the executors, the approval rules and
# every test that asserts which handler ran.
ACTIONS: dict[str, str] = {
    "list_repositories": "github_list_repositories",
    "list_branches": "github_list_branches",
    "list_pull_requests": "github_list_pull_requests",
    "list_pull_request_files": "github_list_pull_request_files",
    "list_check_runs": "github_list_check_runs",
    "list_issues": "github_list_assigned_issues",
    "list_commits": "github_list_repository_commits",
    "compare_commits": "github_compare_repository_commits",
    "list_contents": "github_list_repository_contents",
    "read_file": "github_read_repository_file",
    "search_code": "github_search_repository_code",
    "get_commit": "github_get_commit",
    "create_branch": "github_create_branch",
    "delete_branch": "github_delete_branch",
    "create_pull_request": "github_create_pull_request",
    "merge_pull_request": "github_merge_pull_request",
    "update_file": "github_update_repository_file",
}

# What each action must be given. A single JSON schema cannot express "title is required for
# create_pull_request but not for list_branches", so the requirement lives here and expand()
# enforces it - which is also what makes the error specific instead of a generic refusal.
REQUIRED: dict[str, tuple[str, ...]] = {
    "list_check_runs": ("repository",),
    "get_commit": ("repository", "sha"),
    "create_branch": ("repository", "branch"),
    "delete_branch": ("repository",),
    "create_pull_request": ("repository", "title", "head"),
    "merge_pull_request": ("repository", "number"),
    "read_file": ("repository", "path"),
    "search_code": ("repository", "query"),
    "compare_commits": ("repository", "base", "head"),
    "update_file": ("repository", "path", "content", "message"),
}

# The actions that change something. The approval rules key off the internal name, so this is
# only used to describe the tool and to reject an unknown action early.
WRITE_ACTIONS = frozenset(
    {
        "create_branch",
        "delete_branch",
        "create_pull_request",
        "merge_pull_request",
        "update_file",
    }
)

TOOL_NAME = "github"

# The arguments that must be whole numbers. A model that sends "abc" for one of them used to reach
# int() inside the plugin, and the ValueError was caught by the same handler that reports a
# transport failure - so a typo in the arguments came back as "GitHub is not responding right now",
# which is not true and sends the user away to retry a call that can never work.
NUMERIC: tuple[str, ...] = ("per_page", "limit", "number")

# The union of what the seventeen tools needed, with one line each. Anything an action does not
# use is ignored by its handler, which already reads only the keys it knows.
_PARAMETERS: dict[str, Any] = {
    "action": {
        "type": "STRING",
        "enum": list(ACTIONS),
        "description": "What to do. list_repositories, list_branches, list_pull_requests, "
        "list_pull_request_files, list_check_runs, list_issues, list_commits, compare_commits, "
        "list_contents, read_file, search_code, get_commit, create_branch, delete_branch, "
        "create_pull_request, merge_pull_request, update_file.",
    },
    "repository": {"type": "STRING", "description": "owner/name, if known."},
    "repository_hint": {"type": "STRING", "description": "Repo name the user said, when the owner is unknown."},
    "branch": {"type": "STRING", "description": "Branch name."},
    "from_ref": {"type": "STRING", "description": "Branch to start from."},
    "ref": {"type": "STRING", "description": "Commit, branch or tag."},
    "sha": {"type": "STRING", "description": "Commit sha."},
    "base": {"type": "STRING", "description": "Branch to merge into."},
    "head": {"type": "STRING", "description": "Branch to merge from."},
    "path": {"type": "STRING", "description": "File or directory path."},
    "content": {"type": "STRING", "description": "New file content."},
    "message": {"type": "STRING", "description": "Commit message."},
    "query": {"type": "STRING", "description": "Code search text."},
    "number": {"type": "INTEGER", "description": "Pull request number."},
    "per_page": {"type": "INTEGER", "description": "How many to return, 1 through 100."},
    "limit": {"type": "INTEGER", "description": "How many to return."},
    "page": {"type": "INTEGER", "description": "Which page of results, from 1."},
    "state": {"type": "STRING", "description": "Pull requests: open, closed or all."},
    "title": {"type": "STRING", "description": "Pull request title."},
    "body": {"type": "STRING", "description": "Pull request description."},
    "method": {"type": "STRING", "description": "Merge method: merge, squash or rebase."},
    "keep": {"type": "STRING", "description": "Branch to keep when deleting the rest."},
    "branches": {"type": "ARRAY", "description": "Branch names to delete."},
    # update_file refuses a missing sha unless the call says the file is new, and nothing offered the
    # flag - so a new file could never be created: it always needed the sha of one that already existed.
    "create": {"type": "BOOLEAN", "description": "True when writing a file that does not exist yet."},
}

DECLARATION: dict[str, Any] = {
    "name": TOOL_NAME,
    "description": (
        "Read or change a GitHub repository: repositories, branches, pull requests, checks, "
        "commits, files, issues, code search. Pick the action first. Read actions need nothing "
        "else; a write is held for the user's approval before it runs."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": _PARAMETERS,
        "required": ["action"],
    },
}


class UnknownAction(ValueError):
    """An action outside the enum. Raised rather than guessed at."""


class BadArgument(ValueError):
    """An argument that is present but cannot be used."""


class MissingArguments(ValueError):
    """An action that cannot run without something the model did not supply."""

    def __init__(self, action: str, missing: list[str]) -> None:
        self.action = action
        self.missing = tuple(missing)
        super().__init__(
            f"github {action} needs {', '.join(missing)}. "
            f"Ask the user for {'them' if len(missing) > 1 else 'it'}, or supply it and try again."
        )


def expand(arguments: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """`github` + action -> the internal tool name and its arguments.

    The action is removed from the arguments: the handlers never took it, and passing it through
    would put an unknown key into their payload.
    """
    action = str((arguments or {}).get("action") or "").strip().casefold()
    if action not in ACTIONS:
        raise UnknownAction(
            f"Unknown GitHub action {action!r}. Use one of: {', '.join(sorted(ACTIONS))}."
        )
    rest = {key: value for key, value in (arguments or {}).items() if key != "action"}

    # "how many" is called `limit` by the supervisor and `per_page` by the plugin, and the
    # collapsed schema offers both names, so the model picks either. Whichever it sent, the
    # handler it lands on has to find its own: otherwise the number is silently ignored and the
    # answer comes back with the default count, which looks like the tool ignoring the user.
    if rest.get("per_page") in (None, "") and rest.get("limit") not in (None, ""):
        rest["per_page"] = rest["limit"]
    if rest.get("limit") in (None, "") and rest.get("per_page") not in (None, ""):
        rest["limit"] = rest["per_page"]

    for name in NUMERIC:
        value = rest.get(name)
        if value in (None, ""):
            continue
        try:
            rest[name] = int(value)
        except (TypeError, ValueError):
            raise BadArgument(
                f"github {action}: {name} has to be a whole number, and {value!r} is not one."
            ) from None

    # A string argument has to be a string. A list where a repository name belongs reached the
    # URL builder and came back as a transport failure, which blamed GitHub for the model's shape.
    # branches is the one argument the schema declares as a list, so it is the one a list may carry.
    # Rejecting every list made it unusable: the model sent the shape the schema asked for and was
    # told the shape was wrong.
    if isinstance(rest.get("branches"), (list, tuple)):
        rest["branches"] = [str(name).strip() for name in rest["branches"] if str(name or "").strip()]

    for key, value in list(rest.items()):
        if key == "branches" and isinstance(value, list):
            continue
        if isinstance(value, (list, dict, tuple, set)):
            raise BadArgument(
                f"{TOOL_NAME} {action}: {key} has to be a single value, and that is a "
                f"{type(value).__name__}."
            )

    # A required string that is only spaces is not supplied. It used to pass, so a branch named
    # "  " reached GitHub - a name that looks empty and is not.
    for key, value in list(rest.items()):
        if isinstance(value, str):
            rest[key] = value.strip()

    # The schema offers repository_hint for "the repo name the user said, when the owner is unknown",
    # and every handler reads `repository`. Nothing joined them, so a call that named its repository
    # the way the schema invites arrived with an empty one, was refused as missing its arguments, and
    # the model - handed no reason - told the user GitHub was not responding. One place, because the
    # argument is the same for every action.
    if rest.get("repository") in (None, "") and rest.get("repository_hint") not in (None, ""):
        rest["repository"] = rest["repository_hint"]

    missing = [
        name for name in REQUIRED.get(action, ())
        if rest.get(name) in (None, "", [])
    ]
    if missing:
        raise MissingArguments(action, missing)

    return ACTIONS[action], rest
