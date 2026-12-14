"""A tool that keeps failing is skipped for a while, and a failure is fed back once.

Two things a tool loop needs and did not have.

**A retry with the reason.** When a tool fails, the model got the failure as the tool's result
and was free to call the same tool with the same arguments again, which it did - burning rounds
until the cap. The failure is now handed back with a sentence saying what went wrong, and the
model is told to change something or ask the user. That is the difference between a loop and a
recovery.

**A breaker.** A connector that is down fails every call, and every call costs a round and a
provider request. After a few consecutive failures the tool is skipped for a short window and
the model is told so, with the reason, rather than being left to try again.

Both live here rather than in the loop so the state is in one place, and both are process-local:
this is protection against a bad minute, not a distributed circuit breaker. A restart clears it,
which is the right behaviour for the failure it is built for.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

# Consecutive failures before a tool is skipped.
BREAKER_THRESHOLD = 3
# How long it stays skipped. Long enough for a flaky connector to recover, short enough that a
# fixed one is usable again without a restart.
BREAKER_COOLDOWN_SECONDS = 60.0
# The same tool failing twice in one turn is not a recovery, it is a loop.
MAX_SAME_TOOL_FAILURES = 2


@dataclass
class _State:
    failures: int = 0
    opened_at: float = 0.0


_lock = threading.Lock()
_states: dict[str, _State] = {}


def _key(user_id: str, tool: str) -> str:
    return f"{str(user_id or '').strip()}::{str(tool or '').strip()}"


def is_open(user_id: str, tool: str, *, now: float | None = None) -> bool:
    """True when the tool is skipped for this user right now."""
    moment = time.monotonic() if now is None else now
    with _lock:
        state = _states.get(_key(user_id, tool))
        if state is None or not state.opened_at:
            return False
        if moment - state.opened_at >= BREAKER_COOLDOWN_SECONDS:
            # The cooldown is over: let the next call through and see.
            state.opened_at = 0.0
            state.failures = 0
            return False
        return True


def record_success(user_id: str, tool: str) -> None:
    with _lock:
        _states.pop(_key(user_id, tool), None)


def record_failure(user_id: str, tool: str, *, now: float | None = None) -> None:
    moment = time.monotonic() if now is None else now
    with _lock:
        state = _states.setdefault(_key(user_id, tool), _State())
        state.failures += 1
        if state.failures >= BREAKER_THRESHOLD:
            state.opened_at = moment


def reset() -> None:
    """For tests, and for an operator who has just fixed the connector."""
    with _lock:
        _states.clear()


def _spoken(tool: str) -> str:
    """The tool's name as a person would say it.

    The breaker keys on the handler - github_list_branches, prepare_email_to_send - because that is
    what fails. Those names were reaching the model, and the model repeats what it is told, so a
    user read "github_list_branches is being skipped" in the middle of a reply. The app calls it
    GitHub and Email; so does this.
    """
    name = str(tool or "").strip()
    if name.startswith("github_"):
        return "GitHub"
    if name.endswith(("_email", "_emails", "_email_drafts")) or name.startswith(
        ("prepare_email", "create_email", "update_email", "search_email", "read_email",
         "list_email", "list_recent_email", "count_inbox")
    ):
        return "Email"
    if name.startswith("instagram_"):
        return "Instagram"
    if name.startswith("code_"):
        return "the code tools"
    return name.replace("_", " ") or "that tool"


def skip_message(tool: str) -> str:
    """What the model is told instead of running a tool that is known to be down."""
    return (
        f"{_spoken(tool)} is being skipped for a short while because it failed repeatedly. "
        "Tell the user it is not working right now and what they can do instead. "
        "Do not try it again in this turn."
    )


def retry_hint(tool: str, reason: str) -> str:
    """The failure, said in a way that asks for a different next step."""
    clean = " ".join(str(reason or "").split())[:200]
    return (
        # _spoken, not the raw name: "read_email did not succeed" reached the user, because the
        # model repeats what it is told. The skip message was fixed for this and this one was not.
        f"{_spoken(tool)} did not succeed: {clean}. "
        "Do not call it again with the same arguments. Either fix what it asked for, "
        "call a different tool, or tell the user what is needed."
    )


@dataclass
class TurnAttempts:
    """How many times each tool failed during one turn, so a loop cannot form."""

    failures: dict[str, int] = field(default_factory=dict)

    def failed(self, tool: str) -> int:
        count = self.failures.get(tool, 0) + 1
        self.failures[tool] = count
        return count

    def exhausted(self, tool: str) -> bool:
        return self.failures.get(tool, 0) >= MAX_SAME_TOOL_FAILURES
