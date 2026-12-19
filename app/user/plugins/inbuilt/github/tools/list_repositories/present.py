"""How github_list_repositories shows its answer."""

from __future__ import annotations

from typing import Any


def links(result: dict[str, Any]) -> list[dict[str, str]]:
    """The name and address of each repository, for a copy button and a browser button.

    Apart from the text on purpose: a front end that wants to draw one button per repository should not
    have to parse a sentence to find the address.
    """
    return [
        {"name": str(item.get("full_name") or ""), "url": str(item.get("html_url") or "")}
        for item in (result.get("repositories") or [])
    ]


def present(result: dict[str, Any]) -> str:
    """The answer as the person should read it.

    A count, then each repository as its name with its address on the line below - the address is what
    makes it copyable and openable, and asking for it again costs more than printing it once.
    """
    if not result.get("ok"):
        return str(result.get("message") or "I could not read your repositories.")

    items = links(result)
    if not items:
        return "You have no repositories."

    lines = [f"{len(items)} repositories:", ""]
    for index, item in enumerate(items, start=1):
        lines.append(f"{index}. {item['name']}")
        if item["url"]:
            lines.append(f"   {item['url']}")
    return "\n".join(lines)
