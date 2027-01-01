"""Conversation history in Firestore, written by the server.

The browser never writes chat data directly. It sends the message to the backend and reads
the saved thread back through the backend, using only its backend session id.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Iterable
from uuid import uuid4

SHARED_MESSAGE_LIMIT = 500
_COLLECTION = "conversations"
_SHARES = "conversation_shares"


def _db():
    from app.user.integrations.token_store import firestore_client

    return firestore_client()


def _stamp():
    from firebase_admin import firestore

    return firestore.SERVER_TIMESTAMP


def _increment(value: int):
    from firebase_admin import firestore

    return firestore.Increment(value)


def _iso(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if hasattr(value, "isoformat"):
        return str(value.isoformat())
    return str(value)


def _millis(value: Any) -> float:
    if value is None:
        return 0.0
    if hasattr(value, "timestamp"):
        try:
            return float(value.timestamp()) * 1000.0
        except Exception:
            return 0.0
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() * 1000.0
        except ValueError:
            return 0.0
    return 0.0


def _sources(value: Any) -> list[dict[str, str]]:
    items = value if isinstance(value, list) else []
    out = []
    for item in items:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        if url:
            out.append({"title": str(item.get("title") or "").strip(), "url": url})
    return out


class FirestoreConversationStore:
    """The same contract as ConversationStore, backed by Firestore."""

    def __init__(self, max_messages: int | None = None) -> None:
        self.max_messages = max_messages

    @staticmethod
    def _require_user_id(user_id: str | None) -> str:
        normalized = str(user_id or "").strip()
        if not normalized or len(normalized) > 256:
            raise PermissionError("authenticated user required")
        return normalized

    @staticmethod
    def _assert_owner(data: dict[str, Any] | None, user_id: str | None) -> str:
        requested = FirestoreConversationStore._require_user_id(user_id)
        if data is None:
            raise ValueError("conversation not found")
        owner = str(data.get("userId") or "").strip()
        if not owner:
            raise PermissionError("conversation owner metadata is missing")
        if owner != requested:
            raise PermissionError("conversation belongs to another user")
        return requested

    def _conversation(self, conversation_id: str):
        return _db().collection(_COLLECTION).document(str(conversation_id))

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

        ref = self._conversation(conversation_id)
        snapshot = ref.get()
        existing = snapshot.to_dict() if snapshot.exists else None
        if existing is not None:
            self._assert_owner(existing, owner)
            if str(existing.get("status") or "").casefold() == "closed" or bool(existing.get("closed")):
                raise ValueError("conversation is closed")

        title = str((existing or {}).get("title") or "").strip()
        if not title:
            first_user = next((str(text).strip() for role, text in rows if role == "user"), "")
            title = first_user[:60] if first_user else "New chat"

        batch = _db().batch()
        if existing is None:
            batch.set(
                ref,
                {
                    "userId": owner,
                    "title": title,
                    "createdAt": _stamp(),
                    "updatedAt": _stamp(),
                    "messageCount": 0,
                    "closed": False,
                    "closedAt": None,
                    "status": "open",
                },
            )

        stored_sources = _sources(sources)
        for index, (role, content) in enumerate(rows):
            last_assistant = index == len(rows) - 1 and role == "assistant"
            message_ref = ref.collection("messages").document()
            batch.set(
                message_ref,
                {
                    "role": role,
                    "content": str(content).strip(),
                    "createdAt": _stamp(),
                    "sources": stored_sources if last_assistant else [],
                },
            )

        count_before = int((existing or {}).get("messageCount") or 0)
        update: dict[str, Any] = {
            "userId": owner,
            "updatedAt": _stamp(),
            "messageCount": _increment(len(rows)),
        }
        if title and not str((existing or {}).get("title") or "").strip():
            update["title"] = title
        if self.max_messages is not None and count_before + len(rows) >= self.max_messages:
            update.update({"closed": True, "closedAt": _stamp(), "status": "closed"})
        batch.set(ref, update, merge=True)
        batch.commit()

    def _messages(self, conversation_id: str, limit: int | None = None) -> list[dict[str, Any]]:
        ref = self._conversation(conversation_id)
        docs = list(ref.collection("messages").order_by("createdAt").stream())
        items = [doc.to_dict() or {} for doc in docs]
        if limit is not None and limit > 0:
            items = items[-limit:]
        return items

    def recent(self, conversation_id: str, user_id: str | None = None) -> list[tuple[str, str]]:
        if not conversation_id:
            raise ValueError("conversation_id cannot be empty")
        snapshot = self._conversation(conversation_id).get()
        data = snapshot.to_dict() if snapshot.exists else None
        self._assert_owner(data, user_id)
        items = self._messages(conversation_id, self.max_messages)
        return [(str(item.get("role") or "assistant"), str(item.get("content") or "")) for item in items]

    def load_thread(self, conversation_id: str, user_id: str | None = None) -> dict[str, Any]:
        if not conversation_id:
            raise ValueError("conversation_id cannot be empty")
        snapshot = self._conversation(conversation_id).get()
        data = snapshot.to_dict() if snapshot.exists else None
        self._assert_owner(data, user_id)
        messages = []
        for item in self._messages(conversation_id):
            messages.append({
                "role": str(item.get("role") or "assistant"),
                "content": str(item.get("content") or ""),
                "sources": _sources(item.get("sources")),
            })
        return {"id": conversation_id, "title": str(data.get("title") or "New chat"), "messages": messages}

    def list_for_user(self, user_id: str, limit: int = 50, offset: int = 0) -> list[dict[str, object]]:
        owner = self._require_user_id(user_id)
        if limit <= 0 or limit > 100:
            raise ValueError("limit must be between 1 and 100")
        if offset < 0:
            raise ValueError("offset cannot be negative")
        docs = list(_db().collection(_COLLECTION).where("userId", "==", owner).stream())
        rows = []
        for doc in docs:
            data = doc.to_dict() or {}
            rows.append((doc.id, data))
        rows.sort(key=lambda item: _millis(item[1].get("updatedAt")), reverse=True)
        out = []
        for doc_id, data in rows[offset: offset + limit]:
            closed = bool(data.get("closed")) or str(data.get("status") or "").casefold() == "closed"
            out.append({
                "conversation_id": doc_id,
                "status": "closed" if closed else "open",
                "title": str(data.get("title") or "").strip() or "New chat",
                "message_count": int(data.get("messageCount") or 0),
                "created_at": _iso(data.get("createdAt")),
                "updated_at": _iso(data.get("updatedAt")),
                "closed_at": _iso(data.get("closedAt")) or None,
                "updated_ms": int(_millis(data.get("updatedAt"))),
            })
        return out

    def message_count(self, conversation_id: str, user_id: str | None = None) -> int:
        if not conversation_id:
            raise ValueError("conversation_id cannot be empty")
        snapshot = self._conversation(conversation_id).get()
        data = snapshot.to_dict() if snapshot.exists else None
        self._assert_owner(data, user_id)
        if data and data.get("messageCount") is not None:
            return int(data.get("messageCount") or 0)
        return len(self._messages(conversation_id))

    def is_closed(self, conversation_id: str, user_id: str | None = None) -> bool:
        if not conversation_id:
            raise ValueError("conversation_id cannot be empty")
        owner = self._require_user_id(user_id)
        snapshot = self._conversation(conversation_id).get()
        if not snapshot.exists:
            return False
        data = snapshot.to_dict() or {}
        self._assert_owner(data, owner)
        return bool(data.get("closed")) or str(data.get("status") or "").casefold() == "closed"

    def close(self, conversation_id: str, user_id: str | None = None) -> None:
        if not conversation_id:
            raise ValueError("conversation_id cannot be empty")
        ref = self._conversation(conversation_id)
        snapshot = ref.get()
        self._assert_owner(snapshot.to_dict() if snapshot.exists else None, user_id)
        ref.set({"closed": True, "closedAt": _stamp(), "status": "closed", "updatedAt": _stamp()}, merge=True)

    def delete(self, conversation_id: str, user_id: str | None = None) -> None:
        if not conversation_id:
            raise ValueError("conversation_id cannot be empty")
        ref = self._conversation(conversation_id)
        snapshot = ref.get()
        self._assert_owner(snapshot.to_dict() if snapshot.exists else None, user_id)
        docs = list(ref.collection("messages").stream())
        for start in range(0, len(docs), 400):
            batch = _db().batch()
            for doc in docs[start:start + 400]:
                batch.delete(doc.reference)
            batch.commit()
        for share in _db().collection(_SHARES).where("conversationId", "==", conversation_id).stream():
            share.reference.delete()
        ref.delete()

    def rename(self, conversation_id: str, title: str, user_id: str | None = None) -> str:
        if not conversation_id:
            raise ValueError("conversation_id cannot be empty")
        cleaned = " ".join(str(title or "").split())
        if not cleaned:
            raise ValueError("title cannot be empty")
        if len(cleaned) > 120:
            raise ValueError("title must be at most 120 characters")
        ref = self._conversation(conversation_id)
        snapshot = ref.get()
        self._assert_owner(snapshot.to_dict() if snapshot.exists else None, user_id)
        ref.set({"title": cleaned, "updatedAt": _stamp()}, merge=True)
        return cleaned

    def truncate(self, conversation_id: str, keep_count: int, user_id: str | None = None) -> int:
        if not conversation_id:
            raise ValueError("conversation_id cannot be empty")
        ref = self._conversation(conversation_id)
        snapshot = ref.get()
        self._assert_owner(snapshot.to_dict() if snapshot.exists else None, user_id)
        docs = list(ref.collection("messages").order_by("createdAt").stream())
        keep = max(0, int(keep_count))
        removed = docs[keep:]
        for start in range(0, len(removed), 400):
            batch = _db().batch()
            for doc in removed[start:start + 400]:
                batch.delete(doc.reference)
            batch.commit()
        if removed:
            ref.set({"updatedAt": _stamp(), "messageCount": _increment(-len(removed))}, merge=True)
        return len(removed)

    def create_share(self, conversation_id: str, user_id: str | None = None) -> str:
        if not conversation_id:
            raise ValueError("conversation_id cannot be empty")
        ref = self._conversation(conversation_id)
        snapshot = ref.get()
        self._assert_owner(snapshot.to_dict() if snapshot.exists else None, user_id)
        share_id = uuid4().hex
        _db().collection(_SHARES).document(share_id).set({
            "conversationId": conversation_id,
            "userId": self._require_user_id(user_id),
            "createdAt": _stamp(),
        })
        return share_id

    def _share_conversation(self, share_id: str) -> str | None:
        if not share_id:
            return None
        snapshot = _db().collection(_SHARES).document(str(share_id)).get()
        if not snapshot.exists:
            return None
        return str((snapshot.to_dict() or {}).get("conversationId") or "") or None

    def shared_thread(self, share_id: str) -> list[tuple[str, str]] | None:
        conversation_id = self._share_conversation(share_id)
        if not conversation_id:
            return None
        items = self._messages(conversation_id, SHARED_MESSAGE_LIMIT)
        return [(str(item.get("role") or "assistant"), str(item.get("content") or "")) for item in items]

    def shared_thread_view(self, share_id: str) -> dict[str, object] | None:
        conversation_id = self._share_conversation(share_id)
        if not conversation_id:
            return None
        snapshot = self._conversation(conversation_id).get()
        title = str((snapshot.to_dict() or {}).get("title") or "").strip() if snapshot.exists else ""
        items = self._messages(conversation_id, SHARED_MESSAGE_LIMIT + 1)
        return {
            "title": title,
            "messages": [(str(item.get("role") or "assistant"), str(item.get("content") or "")) for item in items],
        }

    def purge_expired_closed(self, max_age_days: int = 7) -> int:
        if max_age_days <= 0:
            raise ValueError("max_age_days must be greater than zero")
        cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
        removed = 0
        docs = list(_db().collection(_COLLECTION).where("closed", "==", True).stream())
        for doc in docs:
            data = doc.to_dict() or {}
            closed_at = data.get("closedAt")
            if closed_at is None or _millis(closed_at) > cutoff.timestamp() * 1000:
                continue
            self.delete(doc.id, str(data.get("userId") or ""))
            removed += 1
        return removed
