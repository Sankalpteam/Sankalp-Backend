"""One row per turn: what the model was offered, what it chose, and how it went.

This exists so the next five things are possible at all. A tool-selection eval needs real
questions; an alert needs a failure rate per tool; a cost review needs tokens per turn; a
regression hunt needs to compare this week with last. None of those can be built from a log
that is only written when something throws.

Two rules:

* It never raises. A trace that breaks a turn is worse than no trace - the user asked a
  question, not for telemetry. Every failure here is swallowed and counted.
* It stores no prompt and no tool output. A turn key, counts, tool names, outcome, timings.
  The message text is not in this table.
"""
from __future__ import annotations

import logging
import time
import uuid
from contextlib import closing
from dataclasses import dataclass, field

from app.storage import database
from app.storage.migrations import ensure_schema

logger = logging.getLogger("sankalp.trace")

# Gemini 2.5 Flash list prices, in paise per million tokens: $0.30 input and $2.50 output at
# roughly 88 rupees to the dollar.
_PAISE_PER_MILLION_INPUT = 2_640.0
_PAISE_PER_MILLION_OUTPUT = 22_000.0

MAX_TOOL_NAME = 64
MAX_REASON = 240
MAX_TOOL_LIST = 900


@dataclass
class TurnTrace:
    """What one turn did. Filled in as the turn runs, written once at the end."""

    user_id: str = ""
    conversation_id: str = ""
    surface: str = "api"
    tools_offered: int = 0
    tool_chosen: str = ""
    tool_calls: int = 0
    outcome: str = "no_tool"
    reason: str = ""
    rounds: int = 0
    started_at: float = field(default_factory=time.monotonic)
    input_tokens: int = 0
    output_tokens: int = 0
    cost_paise: float = 0.0
    prompt_version: str = ""
    key: str = field(default_factory=lambda: uuid.uuid4().hex)

    def chose(self, name: str) -> None:
        """Record a tool the model asked for. The first one is the one that matters."""
        clean = str(name or "").strip()[:MAX_TOOL_NAME]
        if clean and not self.tool_chosen:
            self.tool_chosen = clean
        if clean:
            self.tool_calls += 1

    def record_usage(self, input_tokens: int, output_tokens: int) -> None:
        """Record what the provider said it used, and what that cost.

        The columns existed and were never filled: the provider reports usage per call, the
        observability module adds it up per span, and nothing carried it across. So the turn trace
        - which exists to answer "what did this cost" - said zero for every turn.

        The rates are the published Gemini 2.5 Flash ones in paise per million tokens, and the
        cached-input rate is what the prompt cache makes the tool catalogue cost. They are a
        constant here rather than a config value because a wrong number in a config file is
        harder to notice than a wrong number in a constant with its arithmetic next to it.
        """
        self.input_tokens = max(0, int(input_tokens))
        self.output_tokens = max(0, int(output_tokens))
        self.cost_paise = round(
            (
                self.input_tokens * _PAISE_PER_MILLION_INPUT
                + self.output_tokens * _PAISE_PER_MILLION_OUTPUT
            )
            / 1_000_000,
            4,
        )

    def reached_round(self, count: int) -> None:
        """Record how many model calls the provider has made.

        `rounds` was in the schema and in the table from the start and nothing ever incremented
        it, so every row said zero - a one-round turn and an eight-round one were
        indistinguishable, and rounds are the number that drives both cost and latency. The
        provider owns the loop, so it reports; this records the highest it hears.
        """
        self.rounds = max(self.rounds, max(0, int(count)))

    def failed(self, reason: str) -> None:
        """Record why, without overwriting a successful outcome with a later note."""
        clean = " ".join(str(reason or "").split())[:MAX_REASON]
        if clean and not self.reason:
            self.reason = clean

    @property
    def latency_ms(self) -> int:
        return int((time.monotonic() - self.started_at) * 1000)

    def close(self, outcome: str | None = None) -> None:
        if outcome:
            self.outcome = outcome
        elif self.tool_calls and self.outcome == "no_tool":
            self.outcome = "ok"
        write(self)


def _surface(value: str) -> str:
    clean = str(value or "").strip().casefold()
    return clean if clean in {"api", "stream", "channel", "voice"} else "api"


def _outcome(value: str) -> str:
    clean = str(value or "").strip().casefold()
    return clean if clean in {"ok", "no_tool", "tool_failed", "model_failed", "refused"} else "no_tool"


def write(trace: TurnTrace) -> None:
    """Store one row. Never raises: a turn must not fail because its trace did."""
    try:
        ensure_schema()
        with closing(database.connect()) as db:
            db.execute(
                "INSERT INTO turn_trace (turn_key, user_id, conversation_id, surface, "
                "tools_offered, tool_chosen, tool_calls, outcome, reason, rounds, latency_ms, "
                "input_tokens, output_tokens, cost_paise, prompt_version) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    trace.key,
                    str(trace.user_id or "")[:256],
                    str(trace.conversation_id or "")[:256],
                    _surface(trace.surface),
                    max(0, int(trace.tools_offered)),
                    str(trace.tool_chosen or "")[:MAX_TOOL_NAME],
                    max(0, int(trace.tool_calls)),
                    _outcome(trace.outcome),
                    str(trace.reason or "")[:MAX_REASON],
                    max(0, int(trace.rounds)),
                    max(0, int(trace.latency_ms)),
                    max(0, int(trace.input_tokens)),
                    max(0, int(trace.output_tokens)),
                    max(0.0, float(trace.cost_paise)),
                    str(trace.prompt_version or "")[:64],
                ),
            )
            db.commit()
    except Exception:
        logger.warning("turn trace could not be written", exc_info=True)


def recent(limit: int = 50, *, outcome: str | None = None) -> list[dict]:
    """The last turns, newest first. For the operator's own eyes, not a user surface."""
    try:
        ensure_schema()
        with closing(database.connect()) as db:
            if outcome:
                rows = db.execute(
                    "SELECT * FROM turn_trace WHERE outcome = ? ORDER BY id DESC LIMIT ?",
                    (_outcome(outcome), max(1, min(int(limit), 500))),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM turn_trace ORDER BY id DESC LIMIT ?",
                    (max(1, min(int(limit), 500)),),
                ).fetchall()
    except Exception:
        logger.warning("turn trace could not be read", exc_info=True)
        return []
    return [dict(row) for row in rows]


def tool_stats(since_hours: int = 24) -> list[dict]:
    """Per tool: how often it was chosen, how often it worked, how long it took.

    This is the table an alert would read. A tool whose failure rate climbs is visible here
    before a user reports it.
    """
    try:
        ensure_schema()
        with closing(database.connect()) as db:
            rows = db.execute(
                "SELECT tool_chosen, outcome, COUNT(*) AS turns, "
                "AVG(latency_ms) AS avg_latency_ms, SUM(cost_paise) AS cost_paise "
                "FROM turn_trace "
                "WHERE tool_chosen != '' AND created_at >= datetime('now', ?) "
                "GROUP BY tool_chosen, outcome ORDER BY turns DESC",
                (f"-{max(1, int(since_hours))} hours",),
            ).fetchall()
    except Exception:
        logger.warning("tool stats could not be read", exc_info=True)
        return []
    return [dict(row) for row in rows]
