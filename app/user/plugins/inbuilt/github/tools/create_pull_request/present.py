"""How github_create_pull_request shows its answer."""

from __future__ import annotations

from typing import Any


def present(result: dict[str, Any]) -> str:
    """The answer as the person should read it.

    The number, the title, the two branches and the address. The address is what they need to open it,
    and asking for it again costs more than printing it once.
    """
    if not result.get("ok"):
        return str(result.get("message") or "I could not open that pull request.")

    number = result.get("number") or 0
    title = str(result.get("title") or "")
    head = str(result.get("head") or "")
    base = str(result.get("base") or "")
    # html_url is what GitHub calls it; url is what this reads. One of them was missing, so the
    # link never reached the answer.
    url = str(result.get("url") or result.get("html_url") or "")

    lines = [f"PR #{number} created", f'"{title}" — {head} → {base}']
    if url:
        lines.append(url)
    return "\n".join(lines)
