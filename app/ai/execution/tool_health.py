"""Per-tool health, from the trace table.

The trace records what the model chose and how it went. This turns those rows into the two
numbers an operator acts on: how often a tool is chosen, and how often it fails. A tool whose
failure rate climbs is visible here before a user reports it.

Nothing in this module raises. A health check that breaks the service it is checking is worse
than no check.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

from app.ai.execution import turn_trace

logger = logging.getLogger("sankalp.tool_health")

# Below this many turns a rate is noise: one failure out of two is not 50 percent.
MIN_TURNS_FOR_RATE = 5
# A tool failing more than this share of its calls is worth waking someone for.
FAILURE_RATE_ALERT = 0.25


@dataclass(frozen=True)
class ToolHealth:
    tool: str
    turns: int
    ok: int
    failed: int
    avg_latency_ms: int
    cost_paise: float

    @property
    def failure_rate(self) -> float:
        return (self.failed / self.turns) if self.turns else 0.0

    @property
    def alerting(self) -> bool:
        """Enough turns to mean something, and failing more than the threshold."""
        return self.turns >= MIN_TURNS_FOR_RATE and self.failure_rate > FAILURE_RATE_ALERT

    def as_dict(self) -> dict:
        return {
            "tool": self.tool,
            "turns": self.turns,
            "ok": self.ok,
            "failed": self.failed,
            "failure_rate": round(self.failure_rate, 3),
            "avg_latency_ms": self.avg_latency_ms,
            "cost_paise": round(self.cost_paise, 2),
            "alerting": self.alerting,
        }


def per_tool(since_hours: int = 24) -> list[ToolHealth]:
    """Every tool chosen in the window, with its counts. Sorted worst-first."""
    rows = turn_trace.tool_stats(since_hours=since_hours)

    merged: dict[str, dict] = {}
    for row in rows:
        tool = str(row.get("tool_chosen") or "")
        if not tool:
            continue
        entry = merged.setdefault(
            tool,
            {"turns": 0, "ok": 0, "failed": 0, "latency": 0.0, "cost": 0.0, "latency_rows": 0},
        )
        turns = int(row.get("turns") or 0)
        entry["turns"] += turns
        if str(row.get("outcome") or "") in {"ok", "no_tool"}:
            entry["ok"] += turns
        else:
            entry["failed"] += turns
        entry["cost"] += float(row.get("cost_paise") or 0.0)
        if row.get("avg_latency_ms") is not None:
            entry["latency"] += float(row["avg_latency_ms"]) * turns
            entry["latency_rows"] += turns

    health = [
        ToolHealth(
            tool=tool,
            turns=entry["turns"],
            ok=entry["ok"],
            failed=entry["failed"],
            avg_latency_ms=int(entry["latency"] / entry["latency_rows"]) if entry["latency_rows"] else 0,
            cost_paise=entry["cost"],
        )
        for tool, entry in merged.items()
    ]
    return sorted(health, key=lambda item: (-item.failure_rate, -item.turns))


def alerting_tools(since_hours: int = 24) -> list[ToolHealth]:
    """The tools worth a page: enough turns to mean something, and failing."""
    return [item for item in per_tool(since_hours) if item.alerting]


def summary(since_hours: int = 24) -> dict:
    """One object for a dashboard or a log line."""
    tools = per_tool(since_hours)
    return {
        "window_hours": since_hours,
        "tools": [item.as_dict() for item in tools],
        "alerting": [item.tool for item in tools if item.alerting],
        "turns": sum(item.turns for item in tools),
        "cost_paise": round(sum(item.cost_paise for item in tools), 2),
    }
