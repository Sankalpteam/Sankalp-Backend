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
    return ACTIONS[action], rest
