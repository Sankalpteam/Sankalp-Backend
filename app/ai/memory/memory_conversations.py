"""Conversation history held in memory, for the tests.

The same public methods and return shapes as ConversationStore, with no database and no
file behind it. Chat lives in Firestore in production; tests use this store so the suite
does not need a Firebase service account or a conversation table in SQLite.
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable
from uuid import uuid4

# How much of a thread a share link renders. Kept in step with ConversationStore.
SHARED_MESSAGE_LIMIT = 500


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class InMemoryConversationStore:
    """A conversation store that lives only for the life of the object."""

    def __init__(self, max_messages: int | None = None) -> None:
        if max_messages is not None and max_messages <= 0:
            raise ValueError("max_messages must be greater than zero when provided")
        self.max_messages = max_messages
        self._lock = threading.RLock()
        self._conversations: dict[str, dict[str, Any]] = {}
        self._messages: dict[str, list[tuple[str, str]]] = {}
        self._shares: dict[str, dict[str, Any]] = {}
        self._order: dict[str, int] = {}
        self._counter = 0

    @staticmethod
    def _require_user_id(user_id: str | None) -> str:
        normalized = (user_id or "").strip()
        if not normalized or len(normalized) > 256:
            raise PermissionError("authenticated user required")
        return normalized

    @staticmethod
    def _assert_owner(row: dict[str, Any] | None, user_id: str | None) -> str:
        requested = InMemoryConversationStore._require_user_id(user_id)
        if row is None:
            raise ValueError("conversation not found")
        owner = str(row.get("user_id") or "").strip()
        if not owner:
            raise PermissionError("conversation owner metadata is missing")
        if owner != requested:
            raise PermissionError("conversation belongs to another user")
        return requested

    def _touch(self, conversation_id: str) -> None:
        self._counter += 1
        self._order[conversation_id] = self._counter

    def append(
        self,
        conversation_id: str,
        messages: Iterable[tuple[str, str]],
        user_id: str | None = None,
        sources: list[dict[str, str]] | None = None,
    ) -> None:
        rows = list(messages)
        if not conversation_id:
            raise ValueError("conversation_id cannot be empty")
        owner = self._require_user_id(user_id)
        if not rows:
            return
        for role, content in rows:
            if role not in {"user", "assistant"}:
                raise ValueError("message role must be user or assistant")
            if not str(content).strip():
                raise ValueError("message content cannot be empty")

        with self._lock:
            current = self._conversations.get(conversation_id)
            if current is None:
                now = _stamp()
                current = {
                    "conversation_id": conversation_id,
                    "user_id": owner,
                    "status": "open",
                    "title": "",
                    "created_at": now,
                    "updated_at": now,
                    "closed_at": None,
                }
                self._conversations[conversation_id] = current
                self._messages[conversation_id] = []
                self._touch(conversation_id)
            else:
                self._assert_owner(current, owner)
                if current["status"] == "closed":
                    raise ValueError("conversation is closed")

            stored = self._messages.setdefault(conversation_id, [])
            for role, content in rows:
                stored.append((role, str(content).strip()))
            current["updated_at"] = _stamp()
            self._touch(conversation_id)

            if self.max_messages is not None and len(stored) >= self.max_messages:
                current["status"] = "closed"
                current["closed_at"] = _stamp()

    def recent(self, conversation_id: str, user_id: str | None = None) -> list[tuple[str, str]]:
        if not conversation_id:
            raise ValueError("conversation_id cannot be empty")
        with self._lock:
            row = self._conversations.get(conversation_id)
            self._assert_owner(row, user_id)
            messages = list(self._messages.get(conversation_id, []))
        if self.max_messages is None:
            return messages
        return messages[-self.max_messages:]

    def list_for_user(
        self, user_id: str, limit: int = 50, offset: int = 0
    ) -> list[dict[str, object]]:
        owner = self._require_user_id(user_id)
        if limit <= 0 or limit > 100:
            raise ValueError("limit must be between 1 and 100")
        if offset < 0:
            raise ValueError("offset cannot be negative")
        with self._lock:
            rows = [
                row
                for row in self._conversations.values()
                if str(row.get("user_id") or "").strip() == owner
            ]
            rows.sort(
                key=lambda row: (
                    str(row.get("updated_at") or ""),
                    self._order.get(str(row.get("conversation_id") or ""), 0),
                ),
                reverse=True,
            )
            page = rows[offset: offset + limit]
            return [
                {
                    "conversation_id": row["conversation_id"],
                    "status": row["status"],
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                    "closed_at": row["closed_at"],
                }
                for row in page
            ]

    def message_count(self, conversation_id: str, user_id: str | None = None) -> int:
        if not conversation_id:
            raise ValueError("conversation_id cannot be empty")
        with self._lock:
            row = self._conversations.get(conversation_id)
            self._assert_owner(row, user_id)
            return len(self._messages.get(conversation_id, []))

    def is_closed(self, conversation_id: str, user_id: str | None = None) -> bool:
        if not conversation_id:
            raise ValueError("conversation_id cannot be empty")
        owner = self._require_user_id(user_id)
        with self._lock:
            row = self._conversations.get(conversation_id)
            if row is None:
                return False
            self._assert_owner(row, owner)
            return str(row.get("status")) == "closed"

    def close(self, conversation_id: str, user_id: str | None = None) -> None:
        if not conversation_id:
            raise ValueError("conversation_id cannot be empty")
        with self._lock:
            row = self._conversations.get(conversation_id)
            self._assert_owner(row, user_id)
            row["status"] = "closed"
            row["closed_at"] = _stamp()
            row["updated_at"] = _stamp()
            self._touch(conversation_id)

    def delete(self, conversation_id: str, user_id: str | None = None) -> None:
        if not conversation_id:
            raise ValueError("conversation_id cannot be empty")
        with self._lock:
            row = self._conversations.get(conversation_id)
            self._assert_owner(row, user_id)
            self._conversations.pop(conversation_id, None)
            self._messages.pop(conversation_id, None)
            self._order.pop(conversation_id, None)
            for share_id in [
                share_id
                for share_id, share in self._shares.items()
                if share.get("conversation_id") == conversation_id
            ]:
                self._shares.pop(share_id, None)

    def rename(self, conversation_id: str, title: str, user_id: str | None = None) -> str:
        if not conversation_id:
            raise ValueError("conversation_id cannot be empty")

        cleaned = " ".join(str(title or "").split())

        if not cleaned:
            raise ValueError("title cannot be empty")

        if len(cleaned) > 120:
            raise ValueError("title must be at most 120 characters")

        with self._lock:
            row = self._conversations.get(conversation_id)
            self._assert_owner(row, user_id)
            row["title"] = cleaned
            row["updated_at"] = _stamp()
            self._touch(conversation_id)

        return cleaned

    def create_share(self, conversation_id: str, user_id: str | None = None) -> str:
        if not conversation_id:
            raise ValueError("conversation_id cannot be empty")
        with self._lock:
            row = self._conversations.get(conversation_id)
            owner = self._assert_owner(row, user_id)
            share_id = uuid4().hex
            self._shares[share_id] = {
                "share_id": share_id,
                "conversation_id": conversation_id,
                "user_id": owner,
                "created_at": _stamp(),
            }
        return share_id

    def shared_thread(self, share_id: str) -> list[tuple[str, str]] | None:
        if not share_id:
            return None
        with self._lock:
            share = self._shares.get(share_id)
            if share is None:
                return None
            messages = list(self._messages.get(str(share["conversation_id"]), []))
        return messages[-SHARED_MESSAGE_LIMIT:]

    def shared_thread_view(self, share_id: str) -> dict[str, object] | None:
        if not share_id:
            return None
        with self._lock:
            share = self._shares.get(share_id)
            if share is None:
                return None
            conversation_id = str(share["conversation_id"])
            conversation = self._conversations.get(conversation_id) or {}
            title = str(conversation.get("title") or "").strip()
            messages = list(self._messages.get(conversation_id, []))
        return {
            "title": title,
            "messages": messages[-(SHARED_MESSAGE_LIMIT + 1):],
        }

    def purge_expired_closed(self, max_age_days: int = 7) -> int:
        if max_age_days <= 0:
            raise ValueError("max_age_days must be greater than zero")
        cutoff = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        with self._lock:
            ids = [
                conversation_id
                for conversation_id, row in self._conversations.items()
                if row.get("status") == "closed"
                and row.get("closed_at") is not None
                and str(row.get("closed_at")) <= cutoff
            ]
            for conversation_id in ids:
                self._conversations.pop(conversation_id, None)
                self._messages.pop(conversation_id, None)
                self._order.pop(conversation_id, None)
                for share_id in [
                    share_id
                    for share_id, share in self._shares.items()
                    if share.get("conversation_id") == conversation_id
                ]:
                    self._shares.pop(share_id, None)
            return len(ids)
