"""How github_delete_branch shows its answer."""

from __future__ import annotations

from typing import Any


def present(result: dict[str, Any]) -> str:
    """The answer as the person should read it.

    Which branches went and which did not. A partial deletion reported as complete is worse than a
    refusal, so the ones that failed are named with the reason.
    """
    if not result.get("ok"):
        return str(result.get("message") or "I could not delete those branches.")

    deleted = result.get("deleted") or []
    failed = result.get("failed") or []
    repository = str(result.get("repository") or "")

    if not deleted and not failed:
        return "No branch was deleted."

    lines = []
    if deleted:
        lines.append(f"{len(deleted)} branches deleted in {repository}: {', '.join(deleted)}")
    if failed:
        lines.append("")
        lines.append(f"{len(failed)} not deleted:")
        for index, item in enumerate(failed, start=1):
            name = str(item.get("branch") or "")
            reason = str(item.get("message") or "")
            lines.append(f"{index}. {name} — {reason}")
    return "\n".join(lines)
