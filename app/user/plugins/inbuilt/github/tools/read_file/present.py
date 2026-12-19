"""How github_read_repository_file shows its answer."""

from __future__ import annotations

from typing import Any


def present(result: dict[str, Any]) -> str:
    """The file, as the person should read it.

    The path first so the answer says what it is, then the text. Nothing is reshaped: a file's contents
    are the file's contents, and a summary of code is not the code.
    """
    if not result.get("ok"):
        return str(result.get("message") or "I could not read that file.")

    path = str(result.get("path") or "")
    text = str(result.get("text") or "")
    return f"{path}\n\n{text}" if path else text
