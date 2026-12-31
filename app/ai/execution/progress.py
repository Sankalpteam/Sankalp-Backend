"""What the server is doing right now, for the live status line in the chat.

One request, one sink. The tool loop reports a stage and the site it is reading; the stream
drains the sink and sends it as a status event. Nothing here calls a model or a tool, so the
report costs a few bytes and no work.
"""
from __future__ import annotations

import asyncio
from contextvars import ContextVar
from typing import Any

_sink: ContextVar[Any] = ContextVar("sankalp_progress_sink", default=None)


def set_sink(queue: "asyncio.Queue[dict[str, Any]] | None"):
    """Install the queue this request reports to, and return the token to reset it."""

    return _sink.set(queue)


def reset_sink(token) -> None:
    """Reset the sink. A token from another context cannot be reset, so it falls back."""

    try:
        _sink.reset(token)
    except ValueError:
        _sink.set(None)


def report(stage: str, detail: str = "", site: str = "", icon: str = "") -> None:
    """Say what is happening. Never raises: a status line must not cost an answer."""

    queue = _sink.get()

    if queue is None:
        return

    try:
        queue.put_nowait(
            {"type": "status", "stage": stage, "detail": detail, "site": site, "icon": icon}
        )
    except Exception:  # noqa: BLE001 - a full queue is not worth an error
        return
