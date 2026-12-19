"""How github_list_branches shows its answer."""

from __future__ import annotations

from typing import Any


def present(result: dict[str, Any]) -> str:
    """The answer as the person should read it.

    A count, then one branch per line, numbered. The model is not asked to reshape this: a list that
    arrives as a paragraph is a list somebody has to count for themselves.
    """
    if not result.get("ok"):
        return str(result.get("message") or "I could not read the branches.")

    branches = [str(item.get("name") or "") for item in (result.get("branches") or [])]
    total = int(result.get("count") or len(branches))
    repository = str(result.get("repository") or "")

    if not branches:
        return f"{repository} has no branches."

    lines = [f"{total} branches in {repository}:", ""]
    lines.extend(f"{index}. {name}" for index, name in enumerate(branches, start=1))
    return "\n".join(lines)
