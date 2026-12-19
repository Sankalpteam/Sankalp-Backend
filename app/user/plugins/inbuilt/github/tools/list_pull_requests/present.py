"""How github_list_pull_requests shows its answer."""

from __future__ import annotations

from typing import Any


def present(result: dict[str, Any]) -> str:
    """The answer as the person should read it.

    A count, then one pull request per line: number, title, the branch it comes from and goes to, and
    its state. Drafts are marked, because a draft is not waiting for review.
    """
    if not result.get("ok"):
        return str(result.get("message") or "I could not read the pull requests.")

    pulls = result.get("pull_requests") or []
    total = int(result.get("count") or len(pulls))
    repository = str(result.get("repository") or "")

    if not pulls:
        return f"{repository} has no pull requests."

    # A hundred is the page, not the repository's total.
    if total >= 100:
        lines = [f"The {total} most recent pull requests in {repository}:", ""]
    else:
        lines = [f"{total} pull requests in {repository}:", ""]
    for index, item in enumerate(pulls, start=1):
        number = item.get("number") or 0
        title = str(item.get("title") or "")
        head = str(item.get("head") or "")
        base = str(item.get("base") or "")
        state = str(item.get("state") or "")
        draft = " draft" if item.get("draft") else ""
        lines.append(f"{index}. #{number} {title} ({head} → {base}, {state}{draft})".rstrip())
    return "\n".join(lines)
