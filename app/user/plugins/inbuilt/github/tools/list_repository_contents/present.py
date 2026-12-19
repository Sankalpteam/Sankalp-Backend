"""How github_list_repository_contents shows its answer."""

from __future__ import annotations

from typing import Any


def present(result: dict[str, Any]) -> str:
    """The answer as the person should read it.

    Where they are, then one entry per line: name, whether it is a folder or a file, and a file's size.
    A folder has no size, so printing zero for one would be a number that means nothing.
    """
    if not result.get("ok"):
        return str(result.get("message") or "I could not read that folder.")

    entries = result.get("entries") or []
    repository = str(result.get("repository") or "")
    path = str(result.get("path") or "")
    where = f"{repository}/{path}" if path else repository

    if not entries:
        return f"{where} is empty."

    lines = [f"{where} — {len(entries)} items", ""]
    for index, item in enumerate(entries, start=1):
        name = str(item.get("name") or "")
        kind = str(item.get("type") or "")
        size = int(item.get("size") or 0)
        if kind == "dir":
            lines.append(f"{index}. {name}/  folder")
        else:
            lines.append(f"{index}. {name}  {kind}  {size} bytes")
    return "\n".join(lines)
