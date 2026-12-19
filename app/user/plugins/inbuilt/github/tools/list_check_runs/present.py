"""How github_list_check_runs shows its answer."""

from __future__ import annotations

from typing import Any


def present(result: dict[str, Any]) -> str:
    """The answer as the person should read it.

    A count of what passed and what did not, then one run per line with its name and its result. "CI has
    not passed" without saying which check failed sends the person to look it up themselves.
    """
    if not result.get("ok"):
        return str(result.get("message") or "I could not read the checks.")

    runs = result.get("check_runs") or []
    ref = str(result.get("ref") or "")
    failed = result.get("failed") or []
    passed = len(runs) - len(failed)

    if not runs:
        return f"{ref} has no check runs."

    lines = [f"{ref}: {len(runs)} checks — {passed} passed, {len(failed)} failed", ""]
    for index, item in enumerate(runs, start=1):
        name = str(item.get("name") or "")
        conclusion = str(item.get("conclusion") or item.get("status") or "")
        lines.append(f"{index}. {name}  {conclusion}")
    return "\n".join(lines)
