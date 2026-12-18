"""What a tool returns, in one shape.

Every GitHub tool answers with the same envelope, so a caller never has to ask which tool it came
from, and the boundary that keeps tokens out of replies has one thing to inspect.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class ToolReply:
    """The result of one GitHub tool call."""

    integration: str = "github"
    user_id: str = ""
    repository: str = ""
    operation: str = ""
    result: dict[str, Any] = field(default_factory=dict)
    secrets_exposed: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "integration": self.integration,
            "user_id": self.user_id,
            "repository": self.repository,
            "operation": self.operation,
            "result": self.result,
            "secrets_exposed": self.secrets_exposed,
        }


@dataclass(slots=True)
class BranchDeletion:
    """What a delete-branch call did, and what it could not do.

    A partial deletion reported as complete is worse than a refusal, so both lists travel together.
    """

    deleted: list[str] = field(default_factory=list)
    failed: list[dict[str, str]] = field(default_factory=list)
    requested: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "deleted": self.deleted,
            "failed": self.failed,
            "deletedCount": len(self.deleted),
            "failedCount": len(self.failed),
            "requested": self.requested,
        }
