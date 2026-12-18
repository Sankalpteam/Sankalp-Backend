"""GitHub's refusals, in words a person can act on.

GitHub answers 403 for three different problems - no scope, branch protection, rate limit - and 422
for several more. Passing the status through tells the person nothing; these say what to change.
"""

from __future__ import annotations

import httpx


def explain(exc: httpx.HTTPStatusError) -> str:
    status = exc.response.status_code
    body = (exc.response.text or "").casefold()

    if status == 401:
        return "GitHub rejected the saved authorization. Open Plugins, choose GitHub, reconnect."
    if status == 403 and "rate limit" in body:
        return "GitHub's rate limit is reached for this hour. Try again later."
    if status == 403 and "not accessible by personal access token" in body:
        return "The saved GitHub authorization lacks the scope for this. Reconnect and grant repo access."
    if status == 403:
        return "GitHub refused this. The saved authorization may lack the scope, or the branch is protected."
    if status == 404:
        return "GitHub has no such repository, branch or file for this account."
    if status == 422 and "default branch" in body:
        return (
            "That is the repository's default branch, so GitHub will not delete it. "
            "Make another branch the default first."
        )
    if status == 422:
        return "GitHub refused the request as invalid. Check the names and try again."
    return f"GitHub answered {status}. The request did not go through."


def is_default_branch_refusal(exc: httpx.HTTPStatusError) -> bool:
    return exc.response.status_code == 422 and "default branch" in (exc.response.text or "").casefold()
