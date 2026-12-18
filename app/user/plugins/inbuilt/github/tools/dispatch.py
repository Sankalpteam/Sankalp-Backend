"""The tool name to the file that answers it.

Every GitHub tool is one file, and this is the one place that knows which. Adding a tool means adding a
file and a line here - not editing a switch in a service module that already holds twelve others.
"""

from __future__ import annotations

from typing import Any, Awaitable, Callable

from . import (
    compare_commits,
    create_branch,
    create_pull_request,
    delete_branch,
    get_commit,
    list_branches,
    list_check_runs,
    list_commits,
    list_issues,
    list_pull_request_files,
    list_pull_requests,
    list_repositories,
    list_repository_contents,
    merge_pull_request,
    read_file,
    search_code,
    update_file,
)

Runner = Callable[..., Awaitable[dict[str, Any]]]

TOOLS: dict[str, Runner] = {
    "github_list_repositories": list_repositories.run,
    "github_list_branches": list_branches.run,
    "github_list_repository_commits": list_commits.run,
    "github_list_repository_contents": list_repository_contents.run,
    "github_read_repository_file": read_file.run,
    "github_search_repository_code": search_code.run,
    "github_compare_repository_commits": compare_commits.run,
    "github_get_commit": get_commit.run,
    "github_list_pull_requests": list_pull_requests.run,
    "github_list_pull_request_files": list_pull_request_files.run,
    "github_list_assigned_issues": list_issues.run,
    "github_list_check_runs": list_check_runs.run,
    "github_create_branch": create_branch.run,
    "github_delete_branch": delete_branch.run,
    "github_create_pull_request": create_pull_request.run,
    "github_merge_pull_request": merge_pull_request.run,
    "github_update_repository_file": update_file.run,
}


async def dispatch(name: str, user_id: str, arguments: dict[str, Any]) -> dict[str, Any] | None:
    """Answer one tool call, or None if this package does not own that name."""
    runner = TOOLS.get(name)
    if runner is None:
        return None
    try:
        return await runner(user_id=user_id, **(arguments or {}))
    except TypeError as exc:
        # A caller passed an argument the tool does not take. Saying which is more useful than a
        # traceback, and it is the kind of mistake a model makes.
        return {"ok": False, "code": "INVALID_ARGUMENT", "message": f"{name}: {exc}"}
