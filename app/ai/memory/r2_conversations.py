"""Chat history in Cloudflare R2, with a disposable local SQLite FTS5 index.

R2 holds the durable objects:

* ``users/<address>/index.json`` - the conversation list for one person. Every update
  reads the current ETag and sends ``If-Match`` (or ``If-None-Match: *`` for the first
  write), so two writers cannot silently replace each other's index.
* ``conv/<conv_id>/tail.ndjson`` - the newest messages, written from a server buffer on
  every append.
* ``conv/<conv_id>/seg-0001.ndjson.gz`` - sealed 100-message chunks when the tail rolls
  over.

SQLite is only a cache for listing and full-text search. It can be deleted at any time
and rebuilt with :meth:`R2ConversationStore.rebuild_index`.
"""

from __future__ import annotations

import copy
import gzip
import json
import logging
import os
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator
from urllib.parse import quote
from uuid import uuid4

SHARED_MESSAGE_LIMIT = 500
TAIL_MAX_MESSAGES = 100
INDEX_VERSION = 1
_INDEX_RETRIES = 8

logger = logging.getLogger("sankalpvibe.chat")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS r2_chat_conversations (
    conversation_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT '',
    updated_ms INTEGER NOT NULL DEFAULT 0,
    closed_at TEXT,
    last_snippet TEXT NOT NULL DEFAULT '',
    seg_count INTEGER NOT NULL DEFAULT 0,
    msg_count INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_r2_chat_conversations_user
    ON r2_chat_conversations(user_id, updated_ms DESC);
CREATE VIRTUAL TABLE IF NOT EXISTS r2_chat_messages_fts USING fts5(
    content,
    conversation_id UNINDEXED,
    user_id UNINDEXED,
    role UNINDEXED,
    created_at UNINDEXED,
    tokenize='unicode61'
);
"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _iso(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if hasattr(value, "to_datetime"):
        try:
            value = value.to_datetime()
        except Exception:  # noqa: BLE001 - malformed migrated timestamp
            return ""
    if hasattr(value, "isoformat"):
        try:
            if getattr(value, "tzinfo", None) is None:
                value = value.replace(tzinfo=timezone.utc)
            return str(value.isoformat()).replace("+00:00", "Z")
        except Exception:  # noqa: BLE001
            return ""
    if hasattr(value, "timestamp"):
        try:
            return datetime.fromtimestamp(float(value.timestamp()), tz=timezone.utc).isoformat(
                timespec="milliseconds"
            ).replace("+00:00", "Z")
        except Exception:  # noqa: BLE001
            return ""
    return str(value).strip()


def _millis(value: Any) -> int:
    if value is None:
        return 0
    if hasattr(value, "timestamp"):
        try:
            return int(float(value.timestamp()) * 1000.0)
        except Exception:  # noqa: BLE001
            return 0
    if isinstance(value, (int, float)):
        number = float(value)
        return int(number * 1000.0) if number < 10_000_000_000 else int(number)
    text = str(value).strip()
    if not text:
        return 0
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return int(parsed.timestamp() * 1000.0)
    except ValueError:
        pass
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        return int(parsed.timestamp() * 1000.0)
    except ValueError:
        return 0


def _normalize_sources(value: Any) -> list[dict[str, str]]:
    items = value if isinstance(value, list) else []
    out: list[dict[str, str]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        if url:
            out.append({"title": str(item.get("title") or "").strip(), "url": url})
    return out


def _normalize_message(raw: dict[str, Any]) -> dict[str, Any]:
    role = str(raw.get("role") or "assistant").strip()
    if role not in {"user", "assistant"}:
        role = "assistant"
    return {
        "role": role,
        "content": str(raw.get("content") or "").strip(),
        "sources": _normalize_sources(raw.get("sources")),
        "createdAt": _iso(raw.get("createdAt")),
    }


def _safe_part(value: str, field: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{field} cannot be empty")
    if "\x00" in text or "/" in text or "\\" in text or text in {".", ".."}:
        raise ValueError(f"{field} contains an unsafe character")
    return quote(text, safe="@._-+")


def _user_prefix(user_id: str) -> str:
    return f"users/{_safe_part(user_id, 'user_id')}/"


def _index_key(user_id: str) -> str:
    return f"{_user_prefix(user_id)}index.json"


def _conv_prefix(conversation_id: str) -> str:
    return f"conv/{_safe_part(conversation_id, 'conversation_id')}/"


def _share_key(share_id: str) -> str:
    return f"shares/{_safe_part(share_id, 'share_id')}.json"


def _error_code(error: Exception) -> str:
    response = getattr(error, "response", None)
    if isinstance(response, dict):
        detail = response.get("Error") or {}
        return str(detail.get("Code") or "")
    return ""


def _error_status(error: Exception) -> int | None:
    response = getattr(error, "response", None)
    if isinstance(response, dict):
        metadata = response.get("ResponseMetadata") or {}
        try:
            return int(metadata.get("HTTPStatusCode"))
        except (TypeError, ValueError):
            return None
    return None


def _is_missing(error: Exception) -> bool:
    return _error_code(error) in {"NoSuchKey", "NotFound", "404"} or _error_status(error) == 404


def _is_precondition_failed(error: Exception) -> bool:
    return _error_code(error) in {"PreconditionFailed", "412"} or _error_status(error) == 412


def _encode_ndjson(messages: Iterable[dict[str, Any]]) -> bytes:
    return "".join(
        json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n"
        for item in messages
    ).encode("utf-8")


def _decode_ndjson(data: bytes) -> list[dict[str, Any]]:
    text = data.decode("utf-8")
    out: list[dict[str, Any]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        item = json.loads(line)
        if isinstance(item, dict):
            out.append(_normalize_message(item))
    return out


def _split_for_rollover(
    messages: list[dict[str, Any]], tail_max: int
) -> tuple[list[list[dict[str, Any]]], list[dict[str, Any]]]:
    segments: list[list[dict[str, Any]]] = []
    remaining = list(messages)
    while len(remaining) > tail_max:
        segments.append(remaining[:tail_max])
        remaining = remaining[tail_max:]
    return segments, remaining


class R2ConversationStore:
    """The conversation store backed by Cloudflare R2."""

    def __init__(
        self,
        client=None,
        bucket: str | None = None,
        max_messages: int | None = None,
        index_path: Path | str | None = None,
        tail_max_messages: int = TAIL_MAX_MESSAGES,
    ) -> None:
        if max_messages is not None and max_messages <= 0:
            raise ValueError("max_messages must be greater than zero when provided")
        if tail_max_messages <= 0:
            raise ValueError("tail_max_messages must be greater than zero")

        if client is None or bucket is None:
            from app.storage.r2 import r2_bucket, r2_client

            client = client if client is not None else r2_client()
            bucket = bucket if bucket is not None else r2_bucket()

        self.client = client
        self.bucket = str(bucket or "").strip()
        if not self.bucket:
            raise ValueError("R2 bucket is required")
        self.max_messages = max_messages
        self.tail_max_messages = int(tail_max_messages)
        self.index_path = (
            Path(index_path)
            if index_path is not None
            else Path(os.getenv("INDOONE_CONVERSATION_DB", "data/indoone_conversations.sqlite3"))
        )
        self._locks: dict[str, threading.RLock] = {}
        self._locks_guard = threading.Lock()
        self._sqlite_lock = threading.RLock()
        self._index_hydrated = False
        self._memory_connection: sqlite3.Connection | None = None
        if str(self.index_path) == ":memory:":
            self._memory_connection = sqlite3.connect(":memory:", check_same_thread=False)
            self._memory_connection.row_factory = sqlite3.Row
        self._init_index_db()

    # ---- configuration helpers -------------------------------------------------

    @classmethod
    def from_env(cls, max_messages: int | None = None, **kwargs: Any) -> "R2ConversationStore":
        from app.storage.r2 import r2_bucket, r2_client

        return cls(
            client=r2_client(),
            bucket=r2_bucket(),
            max_messages=max_messages,
            **kwargs,
        )

    # ---- low-level R2 ----------------------------------------------------------

    def _lock_for(self, conversation_id: str) -> threading.RLock:
        with self._locks_guard:
            lock = self._locks.get(conversation_id)
            if lock is None:
                lock = threading.RLock()
                self._locks[conversation_id] = lock
            return lock

    def _get_object(self, key: str) -> tuple[bytes, str | None] | None:
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=key)
        except Exception as error:  # noqa: BLE001 - classified by status/code
            if _is_missing(error):
                return None
            raise
        body = response.get("Body")
        try:
            data = body.read() if hasattr(body, "read") else bytes(body or b"")
        finally:
            closer = getattr(body, "close", None)
            if callable(closer):
                closer()
        etag = response.get("ETag")
        return bytes(data), (str(etag) if etag else None)

    def _get_json(self, key: str) -> tuple[dict[str, Any] | None, str | None]:
        found = self._get_object(key)
        if found is None:
            return None, None
        data, etag = found
        if not data:
            return None, etag
        value = json.loads(data.decode("utf-8"))
        if not isinstance(value, dict):
            raise ValueError(f"stored object {key} is not a JSON object")
        return value, etag

    def _put_object(
        self,
        key: str,
        body: bytes,
        *,
        content_type: str | None = None,
        content_encoding: str | None = None,
        if_match: str | None = None,
        if_none_match: str | None = None,
    ) -> None:
        kwargs: dict[str, Any] = {"Bucket": self.bucket, "Key": key, "Body": body}
        if content_type:
            kwargs["ContentType"] = content_type
        if content_encoding:
            kwargs["ContentEncoding"] = content_encoding
        if if_match:
            kwargs["IfMatch"] = if_match
        elif if_none_match:
            kwargs["IfNoneMatch"] = if_none_match
        self.client.put_object(**kwargs)

    def _delete_key(self, key: str) -> None:
        try:
            self.client.delete_object(Bucket=self.bucket, Key=key)
        except Exception as error:  # noqa: BLE001
            if not _is_missing(error):
                raise

    def _list_keys(self, prefix: str) -> list[str]:
        keys: list[str] = []
        token: str | None = None
        while True:
            kwargs: dict[str, Any] = {"Bucket": self.bucket, "Prefix": prefix}
            if token:
                kwargs["ContinuationToken"] = token
            response = self.client.list_objects_v2(**kwargs)
            for item in response.get("Contents") or []:
                key = str(item.get("Key") or "")
                if key:
                    keys.append(key)
            if not response.get("IsTruncated"):
                break
            token = response.get("NextContinuationToken")
            if not token:
                break
        return keys

    # ---- local SQLite index ----------------------------------------------------

    def _connect_index(self) -> sqlite3.Connection:
        if self._memory_connection is not None:
            return self._memory_connection
        if str(self.index_path) != ":memory:":
            self.index_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(
            str(self.index_path), timeout=30.0, check_same_thread=False
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout=30000")
        return connection

    def _init_index_db(self) -> None:
        with self._sqlite_lock:
            connection = self._connect_index()
            try:
                if str(self.index_path) != ":memory:":
                    connection.execute("PRAGMA journal_mode=WAL")
                connection.executescript(_SCHEMA)
                connection.commit()
            finally:
                if connection is not self._memory_connection:
                    connection.close()

    @contextmanager
    def _sqlite(self) -> Iterator[sqlite3.Connection]:
        with self._sqlite_lock:
            connection = self._connect_index()
            try:
                yield connection
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                if connection is not self._memory_connection:
                    connection.close()

    @staticmethod
    def _upsert_summary(connection: sqlite3.Connection, user_id: str, entry: dict[str, Any]) -> None:
        status = str(entry.get("status") or "open").strip().lower()
        if status not in {"open", "closed"}:
            status = "closed" if bool(entry.get("closed")) else "open"
        connection.execute(
            """
            INSERT OR REPLACE INTO r2_chat_conversations
                (conversation_id, user_id, title, status, created_at, updated_at,
                 updated_ms, closed_at, last_snippet, seg_count, msg_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(entry.get("id") or ""),
                user_id,
                str(entry.get("title") or "").strip() or "New chat",
                status,
                _iso(entry.get("createdAt")),
                _iso(entry.get("updatedAt")),
                _millis(entry.get("updatedAt")),
                _iso(entry.get("closedAt")) or None,
                str(entry.get("lastSnippet") or ""),
                int(entry.get("segCount") or 0),
                int(entry.get("msgCount") or 0),
            ),
        )

    @staticmethod
    def _insert_fts_messages(
        connection: sqlite3.Connection,
        user_id: str,
        conversation_id: str,
        messages: Iterable[dict[str, Any]],
    ) -> None:
        connection.executemany(
            """
            INSERT INTO r2_chat_messages_fts
                (content, conversation_id, user_id, role, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (
                    str(message.get("content") or ""),
                    conversation_id,
                    user_id,
                    str(message.get("role") or "assistant"),
                    str(message.get("createdAt") or ""),
                )
                for message in messages
                if str(message.get("content") or "").strip()
            ],
        )

    @staticmethod
    def _clear_fts_conversation(connection: sqlite3.Connection, conversation_id: str) -> None:
        connection.execute(
            "DELETE FROM r2_chat_messages_fts WHERE conversation_id = ?", (conversation_id,)
        )

    def _cache_conversation(
        self,
        user_id: str,
        entry: dict[str, Any],
        messages: Iterable[dict[str, Any]] | None = None,
        *,
        replace_messages: bool = False,
    ) -> None:
        conversation_id = str(entry.get("id") or "")
        if not conversation_id:
            return
        try:
            with self._sqlite() as connection:
                self._upsert_summary(connection, user_id, entry)
                if replace_messages:
                    self._clear_fts_conversation(connection, conversation_id)
                if messages:
                    self._insert_fts_messages(connection, user_id, conversation_id, messages)
        except Exception:  # noqa: BLE001 - the disposable index never fails a chat write
            logger.warning("chat search index update failed", exc_info=True)

    def _remove_cached_conversation(self, user_id: str, conversation_id: str) -> None:
        try:
            with self._sqlite() as connection:
                connection.execute(
                    "DELETE FROM r2_chat_conversations WHERE conversation_id = ? AND user_id = ?",
                    (conversation_id, user_id),
                )
                self._clear_fts_conversation(connection, conversation_id)
        except Exception:  # noqa: BLE001
            logger.warning("chat search index delete failed", exc_info=True)

    def _sync_user_summaries(self, user_id: str) -> None:
        data, _ = self._read_index(user_id)
        entries = data.get("conversations") if isinstance(data, dict) else []
        if not isinstance(entries, list):
            entries = []
        rows = [entry for entry in entries if isinstance(entry, dict) and entry.get("id")]
        try:
            with self._sqlite() as connection:
                existing = {
                    str(row["conversation_id"])
                    for row in connection.execute(
                        "SELECT conversation_id FROM r2_chat_conversations WHERE user_id = ?",
                        (user_id,),
                    ).fetchall()
                }
                current = {str(entry.get("id")) for entry in rows}
                for entry in rows:
                    self._upsert_summary(connection, user_id, entry)
                for stale in existing - current:
                    connection.execute(
                        "DELETE FROM r2_chat_conversations WHERE conversation_id = ? AND user_id = ?",
                        (stale, user_id),
                    )
                    self._clear_fts_conversation(connection, stale)
        except Exception:  # noqa: BLE001
            logger.warning("chat list cache refresh failed", exc_info=True)

    # ---- index helpers ---------------------------------------------------------

    @staticmethod
    def _require_user_id(user_id: str | None) -> str:
        normalized = str(user_id or "").strip()
        if not normalized or len(normalized) > 256:
            raise PermissionError("authenticated user required")
        _safe_part(normalized, "user_id")
        return normalized

    @staticmethod
    def _empty_index(user_id: str) -> dict[str, Any]:
        return {
            "version": INDEX_VERSION,
            "userId": user_id,
            "updatedAt": _now_iso(),
            "conversations": [],
        }

    def _read_index(self, user_id: str) -> tuple[dict[str, Any] | None, str | None]:
        data, etag = self._get_json(_index_key(user_id))
        if data is None:
            return None, None
        data.setdefault("version", INDEX_VERSION)
        data.setdefault("userId", user_id)
        if not isinstance(data.get("conversations"), list):
            data["conversations"] = []
        return data, etag

    @staticmethod
    def _entry_in_index(data: dict[str, Any] | None, conversation_id: str) -> dict[str, Any] | None:
        if not isinstance(data, dict):
            return None
        for entry in data.get("conversations") or []:
            if isinstance(entry, dict) and str(entry.get("id") or "") == conversation_id:
                return entry
        return None

    def _update_index(
        self,
        user_id: str,
        updater: Callable[[dict[str, Any]], dict[str, Any] | None],
    ) -> dict[str, Any]:
        last_error: Exception | None = None
        for attempt in range(_INDEX_RETRIES):
            data, etag = self._read_index(user_id)
            current = copy.deepcopy(data) if data is not None else self._empty_index(user_id)
            updated = updater(current)
            if updated is None:
                return current
            updated.setdefault("version", INDEX_VERSION)
            updated["userId"] = user_id
            updated["updatedAt"] = _iso(updated.get("updatedAt")) or _now_iso()
            conversations = [
                item for item in updated.get("conversations") or [] if isinstance(item, dict)
            ]
            conversations.sort(
                key=lambda item: _millis(item.get("updatedAt")),
                reverse=True,
            )
            updated["conversations"] = conversations
            body = json.dumps(updated, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            try:
                self._put_object(
                    _index_key(user_id),
                    body,
                    content_type="application/json",
                    if_match=etag if data is not None else None,
                    if_none_match=None if data is not None else "*",
                )
                return updated
            except Exception as error:  # noqa: BLE001
                if not _is_precondition_failed(error):
                    raise
                last_error = error
                time.sleep(min(0.02 * (attempt + 1), 0.25))
        raise RuntimeError("conversation index changed too often; retry the request") from last_error

    def _conversation_exists(self, conversation_id: str) -> bool:
        return bool(self._list_keys(_conv_prefix(conversation_id)))

    def _find_owner_of(self, conversation_id: str) -> str | None:
        """Find who owns a conversation when it is not in the caller's own index."""
        for key in self._list_keys("users/"):
            if not key.endswith("/index.json"):
                continue
            data, _ = self._get_json(key)
            if not isinstance(data, dict):
                continue
            owner = str(data.get("userId") or "").strip()
            for entry in data.get("conversations") or []:
                if isinstance(entry, dict) and str(entry.get("id") or "") == conversation_id:
                    return owner
        return None

    def _owner_and_entry(
        self, conversation_id: str, user_id: str | None
    ) -> tuple[str, dict[str, Any]]:
        owner = self._require_user_id(user_id)
        data, _ = self._read_index(owner)
        entry = self._entry_in_index(data, conversation_id)
        if entry is not None:
            return owner, entry
        if self._conversation_exists(conversation_id):
            found = self._find_owner_of(conversation_id)
            if not found:
                raise PermissionError("conversation owner metadata is missing")
            if found != owner:
                raise PermissionError("conversation belongs to another user")
        raise ValueError("conversation not found")

    def _check_new_or_owned(
        self, conversation_id: str, owner: str
    ) -> tuple[dict[str, Any] | None, str | None]:
        data, _ = self._read_index(owner)
        etag = None
        entry = self._entry_in_index(data, conversation_id)
        if entry is not None:
            return entry, etag
        if self._conversation_exists(conversation_id):
            found = self._find_owner_of(conversation_id)
            if not found:
                raise PermissionError("conversation owner metadata is missing")
            if found != owner:
                raise PermissionError("conversation belongs to another user")
            raise ValueError("conversation not found")
        return None, etag

    @staticmethod
    def _make_entry(
        conversation_id: str,
        *,
        title: str,
        created_at: str,
        updated_at: str,
        msg_count: int,
        last_snippet: str,
        seg_count: int,
        status: str = "open",
        closed_at: str | None = None,
    ) -> dict[str, Any]:
        return {
            "id": conversation_id,
            "title": str(title or "").strip() or "New chat",
            "updatedAt": updated_at,
            "msgCount": int(msg_count),
            "lastSnippet": str(last_snippet or ""),
            "segCount": int(seg_count),
            "status": "closed" if status == "closed" else "open",
            "createdAt": created_at,
            "closedAt": closed_at,
        }

    # ---- message objects -------------------------------------------------------

    def _read_tail(self, conversation_id: str) -> list[dict[str, Any]]:
        found = self._get_object(_conv_prefix(conversation_id) + "tail.ndjson")
        if found is None:
            return []
        return _decode_ndjson(found[0])

    def _read_segment(self, key: str) -> list[dict[str, Any]]:
        found = self._get_object(key)
        if found is None:
            return []
        try:
            data = gzip.decompress(found[0])
        except OSError:
            data = found[0]
        return _decode_ndjson(data)

    def _read_messages(
        self, conversation_id: str, limit: int | None = None
    ) -> list[dict[str, Any]]:
        prefix = _conv_prefix(conversation_id)
        keys = self._list_keys(prefix)
        segment_keys = sorted(
            key
            for key in keys
            if key.startswith(prefix + "seg-") and key.endswith(".ndjson.gz")
        )
        tail = self._read_tail(conversation_id)

        if limit is not None and limit > 0:
            if len(tail) >= limit:
                return tail[-limit:]
            collected = list(tail)
            for key in reversed(segment_keys):
                if len(collected) >= limit:
                    break
                chunk = self._read_segment(key)
                need = limit - len(collected)
                collected = chunk[-need:] + collected if need < len(chunk) else chunk + collected
            return collected[-limit:]

        messages: list[dict[str, Any]] = []
        for key in segment_keys:
            messages.extend(self._read_segment(key))
        messages.extend(tail)
        return messages

    def _write_tail(self, conversation_id: str, messages: list[dict[str, Any]]) -> None:
        self._put_object(
            _conv_prefix(conversation_id) + "tail.ndjson",
            _encode_ndjson(messages),
            content_type="application/x-ndjson",
        )

    def _write_segment(
        self, conversation_id: str, number: int, messages: list[dict[str, Any]]
    ) -> None:
        key = f"{_conv_prefix(conversation_id)}seg-{number:04d}.ndjson.gz"
        self._put_object(
            key,
            gzip.compress(_encode_ndjson(messages), mtime=0),
            content_type="application/x-ndjson",
            content_encoding="gzip",
        )

    def _clear_conversation_objects(self, conversation_id: str) -> None:
        for key in self._list_keys(_conv_prefix(conversation_id)):
            self._delete_key(key)

    def flush(self, conversation_id: str | None = None) -> None:
        """Writes are flushed at the end of each append; kept for callers that flush."""
        return None

    # ---- public conversation API ----------------------------------------------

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
        normalized_rows: list[tuple[str, str]] = []
        for role, content in rows:
            if role not in {"user", "assistant"}:
                raise ValueError("message role must be user or assistant")
            text = str(content).strip()
            if not text:
                raise ValueError("message content cannot be empty")
            normalized_rows.append((role, text))

        conv_id = str(conversation_id).strip()
        if not conv_id:
            raise ValueError("conversation_id cannot be empty")
        _safe_part(conv_id, "conversation_id")

        with self._lock_for(conv_id):
            entry, _ = self._check_new_or_owned(conv_id, owner)
            if entry is not None:
                if str(entry.get("status") or "").casefold() == "closed" or bool(entry.get("closed")):
                    raise ValueError("conversation is closed")

            now = _now_iso()
            created_at = _iso((entry or {}).get("createdAt")) or now
            title = str((entry or {}).get("title") or "").strip()
            if not title:
                first_user = next((text for role, text in normalized_rows if role == "user"), "")
                title = first_user[:60] if first_user else "New chat"

            stored_sources = _normalize_sources(sources)
            new_messages: list[dict[str, Any]] = []
            for index, (role, content) in enumerate(normalized_rows):
                is_last_assistant = index == len(normalized_rows) - 1 and role == "assistant"
                new_messages.append(
                    {
                        "role": role,
                        "content": content,
                        "sources": stored_sources if is_last_assistant else [],
                        "createdAt": now,
                    }
                )

            existing_tail = self._read_tail(conv_id) if entry is not None else []
            existing_seg_count = int((entry or {}).get("segCount") or 0)
            combined = existing_tail + new_messages
            sealed, remaining_tail = _split_for_rollover(combined, self.tail_max_messages)
            for offset, segment in enumerate(sealed):
                self._write_segment(conv_id, existing_seg_count + offset + 1, segment)
            self._write_tail(conv_id, remaining_tail)

            new_seg_count = existing_seg_count + len(sealed)
            count_before = int((entry or {}).get("msgCount") or 0)
            new_count = count_before + len(new_messages)
            last_snippet = new_messages[-1]["content"][:160]
            closed_now = bool(self.max_messages is not None and new_count >= self.max_messages)

            def updater(index_data: dict[str, Any]) -> dict[str, Any]:
                conversations = index_data.setdefault("conversations", [])
                current = self._entry_in_index(index_data, conv_id)
                if current is None:
                    conversations.append(
                        self._make_entry(
                            conv_id,
                            title=title,
                            created_at=created_at,
                            updated_at=now,
                            msg_count=len(new_messages),
                            last_snippet=last_snippet,
                            seg_count=len(sealed),
                            status="closed" if closed_now else "open",
                            closed_at=now if closed_now else None,
                        )
                    )
                else:
                    fresh_count = int(current.get("msgCount") or 0) + len(new_messages)
                    fresh_seg_count = int(current.get("segCount") or 0) + len(sealed)
                    current["title"] = str(current.get("title") or "").strip() or title
                    current["createdAt"] = _iso(current.get("createdAt")) or created_at
                    current["updatedAt"] = now
                    current["msgCount"] = fresh_count
                    current["segCount"] = fresh_seg_count
                    current["lastSnippet"] = last_snippet
                    current["status"] = "closed" if closed_now else str(current.get("status") or "open")
                    if closed_now and not current.get("closedAt"):
                        current["closedAt"] = now
                index_data["updatedAt"] = now
                return index_data

            updated_index = self._update_index(owner, updater)
            final_entry = self._entry_in_index(updated_index, conv_id) or self._make_entry(
                conv_id,
                title=title,
                created_at=created_at,
                updated_at=now,
                msg_count=new_count,
                last_snippet=last_snippet,
                seg_count=new_seg_count,
                status="closed" if closed_now else "open",
                closed_at=now if closed_now else None,
            )
            self._cache_conversation(owner, final_entry, new_messages)

    def import_thread(
        self,
        conversation_id: str,
        messages: Iterable[dict[str, Any]],
        user_id: str | None = None,
        *,
        title: str | None = None,
        created_at: Any = None,
        updated_at: Any = None,
        status: str = "open",
        closed_at: Any = None,
    ) -> dict[str, Any]:
        """Replace one conversation in R2. Used by migration and truncation."""
        if not conversation_id:
            raise ValueError("conversation_id cannot be empty")
        owner = self._require_user_id(user_id)
        conv_id = str(conversation_id).strip()
        _safe_part(conv_id, "conversation_id")

        normalized: list[dict[str, Any]] = []
        for raw in messages:
            if isinstance(raw, dict):
                role = str(raw.get("role") or "")
                content = str(raw.get("content") or "").strip()
                msg = {
                    "role": role,
                    "content": content,
                    "sources": _normalize_sources(raw.get("sources")),
                    "createdAt": _iso(raw.get("createdAt")),
                }
            else:
                role, content = raw
                msg = {
                    "role": str(role),
                    "content": str(content).strip(),
                    "sources": [],
                    "createdAt": "",
                }
            if msg["role"] not in {"user", "assistant"}:
                raise ValueError("message role must be user or assistant")
            if not msg["content"]:
                raise ValueError("message content cannot be empty")
            normalized.append(msg)

        with self._lock_for(conv_id):
            existing = self._entry_in_index((self._read_index(owner))[0], conv_id)
            if existing is None and self._conversation_exists(conv_id):
                found = self._find_owner_of(conv_id)
                if found and found != owner:
                    raise PermissionError("conversation belongs to another user")
                if not found:
                    raise PermissionError("conversation owner metadata is missing")

            now = _now_iso()
            created = _iso(created_at) or _iso((existing or {}).get("createdAt")) or now
            updated = _iso(updated_at) or _iso((existing or {}).get("updatedAt")) or now
            if not str(title or "").strip():
                title = str((existing or {}).get("title") or "").strip()
            if not str(title or "").strip():
                first_user = next((msg["content"] for msg in normalized if msg["role"] == "user"), "")
                title = first_user[:60] if first_user else "New chat"
            title = " ".join(str(title).split())[:120]

            for message in normalized:
                if not message["createdAt"]:
                    message["createdAt"] = updated or created

            self._clear_conversation_objects(conv_id)
            sealed, tail = _split_for_rollover(normalized, self.tail_max_messages)
            for number, segment in enumerate(sealed, start=1):
                self._write_segment(conv_id, number, segment)
            self._write_tail(conv_id, tail)

            status_clean = str(status or "open").strip().lower()
            if status_clean not in {"open", "closed"}:
                status_clean = "closed" if bool(status) is True else "open"
            is_closed = status_clean == "closed"
            closed_value = _iso(closed_at) or (updated if is_closed else None)
            last_snippet = normalized[-1]["content"][:160] if normalized else ""
            entry = self._make_entry(
                conv_id,
                title=title,
                created_at=created,
                updated_at=updated,
                msg_count=len(normalized),
                last_snippet=last_snippet,
                seg_count=len(sealed),
                status="closed" if is_closed else "open",
                closed_at=closed_value,
            )

            def updater(index_data: dict[str, Any]) -> dict[str, Any]:
                conversations = [
                    item
                    for item in index_data.get("conversations") or []
                    if str((item or {}).get("id") or "") != conv_id
                ]
                conversations.append(entry)
                index_data["conversations"] = conversations
                index_data["updatedAt"] = updated
                return index_data

            updated_index = self._update_index(owner, updater)
            final_entry = self._entry_in_index(updated_index, conv_id) or entry
            self._cache_conversation(owner, final_entry, normalized, replace_messages=True)
            return dict(final_entry)

    def conversation_meta(
        self, conversation_id: str, user_id: str | None = None
    ) -> dict[str, Any] | None:
        owner = self._require_user_id(user_id)
        data, _ = self._read_index(owner)
        entry = self._entry_in_index(data, str(conversation_id))
        return dict(entry) if entry is not None else None

    def recent(self, conversation_id: str, user_id: str | None = None) -> list[tuple[str, str]]:
        if not conversation_id:
            raise ValueError("conversation_id cannot be empty")
        conv_id = str(conversation_id)
        owner, _entry = self._owner_and_entry(conv_id, user_id)
        messages = self._read_messages(conv_id, self.max_messages)
        return [(str(item.get("role") or "assistant"), str(item.get("content") or "")) for item in messages]

    def load_thread(self, conversation_id: str, user_id: str | None = None) -> dict[str, Any]:
        if not conversation_id:
            raise ValueError("conversation_id cannot be empty")
        conv_id = str(conversation_id)
        _owner, entry = self._owner_and_entry(conv_id, user_id)
        messages = []
        for item in self._read_messages(conv_id):
            messages.append(
                {
                    "role": str(item.get("role") or "assistant"),
                    "content": str(item.get("content") or ""),
                    "sources": _normalize_sources(item.get("sources")),
                }
            )
        return {
            "id": conv_id,
            "title": str(entry.get("title") or "").strip() or "New chat",
            "messages": messages,
        }

    def list_for_user(
        self, user_id: str, limit: int = 50, offset: int = 0
    ) -> list[dict[str, object]]:
        owner = self._require_user_id(user_id)
        if limit <= 0 or limit > 100:
            raise ValueError("limit must be between 1 and 100")
        if offset < 0:
            raise ValueError("offset cannot be negative")
        self._sync_user_summaries(owner)
        with self._sqlite() as connection:
            rows = connection.execute(
                """
                SELECT conversation_id, status, title, msg_count, created_at,
                       updated_at, closed_at, updated_ms
                  FROM r2_chat_conversations
                 WHERE user_id = ?
                 ORDER BY updated_ms DESC, conversation_id ASC
                 LIMIT ? OFFSET ?
                """,
                (owner, limit, offset),
            ).fetchall()
        out: list[dict[str, object]] = []
        for row in rows:
            status = str(row["status"] or "open").casefold()
            out.append(
                {
                    "conversation_id": str(row["conversation_id"]),
                    "status": "closed" if status == "closed" else "open",
                    "title": str(row["title"] or "").strip() or "New chat",
                    "message_count": int(row["msg_count"] or 0),
                    "created_at": str(row["created_at"] or ""),
                    "updated_at": str(row["updated_at"] or ""),
                    "closed_at": str(row["closed_at"]) if row["closed_at"] else None,
                    "updated_ms": int(row["updated_ms"] or 0),
                }
            )
        return out

    def message_count(self, conversation_id: str, user_id: str | None = None) -> int:
        if not conversation_id:
            raise ValueError("conversation_id cannot be empty")
        conv_id = str(conversation_id)
        _owner, entry = self._owner_and_entry(conv_id, user_id)
        if entry.get("msgCount") is not None:
            return int(entry.get("msgCount") or 0)
        return len(self._read_messages(conv_id))

    def is_closed(self, conversation_id: str, user_id: str | None = None) -> bool:
        if not conversation_id:
            raise ValueError("conversation_id cannot be empty")
        owner = self._require_user_id(user_id)
        conv_id = str(conversation_id)
        data, _ = self._read_index(owner)
        entry = self._entry_in_index(data, conv_id)
        if entry is None:
            if self._conversation_exists(conv_id):
                found = self._find_owner_of(conv_id)
                if found and found != owner:
                    raise PermissionError("conversation belongs to another user")
                if not found:
                    raise PermissionError("conversation owner metadata is missing")
            return False
        return (
            str(entry.get("status") or "").casefold() == "closed"
            or bool(entry.get("closed"))
        )

    def close(self, conversation_id: str, user_id: str | None = None) -> None:
        if not conversation_id:
            raise ValueError("conversation_id cannot be empty")
        conv_id = str(conversation_id)
        with self._lock_for(conv_id):
            owner, _entry = self._owner_and_entry(conv_id, user_id)
            now = _now_iso()

            def updater(index_data: dict[str, Any]) -> dict[str, Any]:
                current = self._entry_in_index(index_data, conv_id)
                if current is None:
                    raise ValueError("conversation not found")
                current["status"] = "closed"
                current["closedAt"] = now
                current["updatedAt"] = now
                index_data["updatedAt"] = now
                return index_data

            updated_index = self._update_index(owner, updater)
            final = self._entry_in_index(updated_index, conv_id)
            if final is not None:
                self._cache_conversation(owner, final)

    def delete(self, conversation_id: str, user_id: str | None = None) -> None:
        if not conversation_id:
            raise ValueError("conversation_id cannot be empty")
        conv_id = str(conversation_id)
        with self._lock_for(conv_id):
            owner, _entry = self._owner_and_entry(conv_id, user_id)

            def updater(index_data: dict[str, Any]) -> dict[str, Any]:
                conversations = [
                    item
                    for item in index_data.get("conversations") or []
                    if str((item or {}).get("id") or "") != conv_id
                ]
                index_data["conversations"] = conversations
                index_data["updatedAt"] = _now_iso()
                return index_data

            self._update_index(owner, updater)
            self._clear_conversation_objects(conv_id)
            self._delete_shares_for(conv_id)
            self._remove_cached_conversation(owner, conv_id)

    def _delete_shares_for(self, conversation_id: str) -> None:
        for key in self._list_keys("shares/"):
            try:
                data, _etag = self._get_json(key)
            except Exception:  # noqa: BLE001 - a bad share must not block a delete
                continue
            if isinstance(data, dict) and str(data.get("conversationId") or "") == conversation_id:
                self._delete_key(key)

    def rename(self, conversation_id: str, title: str, user_id: str | None = None) -> str:
        if not conversation_id:
            raise ValueError("conversation_id cannot be empty")
        cleaned = " ".join(str(title or "").split())
        if not cleaned:
            raise ValueError("title cannot be empty")
        if len(cleaned) > 120:
            raise ValueError("title must be at most 120 characters")
        conv_id = str(conversation_id)
        with self._lock_for(conv_id):
            owner, _entry = self._owner_and_entry(conv_id, user_id)
            now = _now_iso()

            def updater(index_data: dict[str, Any]) -> dict[str, Any]:
                current = self._entry_in_index(index_data, conv_id)
                if current is None:
                    raise ValueError("conversation not found")
                current["title"] = cleaned
                current["updatedAt"] = now
                index_data["updatedAt"] = now
                return index_data

            updated_index = self._update_index(owner, updater)
            final = self._entry_in_index(updated_index, conv_id)
            if final is not None:
                self._cache_conversation(owner, final)
        return cleaned

    def truncate(
        self, conversation_id: str, keep_count: int, user_id: str | None = None
    ) -> int:
        if not conversation_id:
            raise ValueError("conversation_id cannot be empty")
        conv_id = str(conversation_id)
        keep = max(0, int(keep_count))
        with self._lock_for(conv_id):
            owner, entry = self._owner_and_entry(conv_id, user_id)
            messages = self._read_messages(conv_id)
            if keep >= len(messages):
                return 0
            kept = messages[:keep]
            removed = len(messages) - keep
            now = _now_iso()
            self.import_thread(
                conv_id,
                kept,
                owner,
                title=str(entry.get("title") or "").strip() or "New chat",
                created_at=entry.get("createdAt"),
                updated_at=now,
                status=str(entry.get("status") or "open"),
                closed_at=entry.get("closedAt"),
            )
            return removed

    def create_share(self, conversation_id: str, user_id: str | None = None) -> str:
        if not conversation_id:
            raise ValueError("conversation_id cannot be empty")
        conv_id = str(conversation_id)
        owner, _entry = self._owner_and_entry(conv_id, user_id)
        share_id = uuid4().hex
        payload = {
            "shareId": share_id,
            "conversationId": conv_id,
            "userId": owner,
            "createdAt": _now_iso(),
        }
        self._put_object(
            _share_key(share_id),
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
            content_type="application/json",
        )
        return share_id

    def import_share(
        self,
        share_id: str,
        conversation_id: str,
        user_id: str | None = None,
        created_at: Any = None,
    ) -> None:
        owner = self._require_user_id(user_id)
        conv_id = str(conversation_id)
        _safe_part(share_id, "share_id")
        _safe_part(conv_id, "conversation_id")
        data, _ = self._read_index(owner)
        if self._entry_in_index(data, conv_id) is None:
            raise ValueError("conversation not found")
        payload = {
            "shareId": str(share_id),
            "conversationId": conv_id,
            "userId": owner,
            "createdAt": _iso(created_at) or _now_iso(),
        }
        self._put_object(
            _share_key(share_id),
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
            content_type="application/json",
        )

    def _share(self, share_id: str) -> dict[str, Any] | None:
        if not share_id:
            return None
        try:
            data, _etag = self._get_json(_share_key(str(share_id)))
        except ValueError:
            return None
        return data

    def share_meta(self, share_id: str) -> dict[str, Any] | None:
        share = self._share(share_id)
        return dict(share) if share is not None else None

    def shared_thread(self, share_id: str) -> list[tuple[str, str]] | None:
        share = self._share(share_id)
        if not share:
            return None
        conv_id = str(share.get("conversationId") or "")
        owner = str(share.get("userId") or "")
        if not conv_id or not owner:
            return None
        try:
            owner = self._require_user_id(owner)
            data, _ = self._read_index(owner)
            if self._entry_in_index(data, conv_id) is None:
                return None
            messages = self._read_messages(conv_id, SHARED_MESSAGE_LIMIT)
        except Exception:  # noqa: BLE001 - a withdrawn share reads as missing
            return None
        return [(str(item.get("role") or "assistant"), str(item.get("content") or "")) for item in messages]

    def shared_thread_view(self, share_id: str) -> dict[str, object] | None:
        share = self._share(share_id)
        if not share:
            return None
        conv_id = str(share.get("conversationId") or "")
        owner = str(share.get("userId") or "")
        if not conv_id or not owner:
            return None
        try:
            owner = self._require_user_id(owner)
            data, _ = self._read_index(owner)
            entry = self._entry_in_index(data, conv_id)
            if entry is None:
                return None
            messages = self._read_messages(conv_id, SHARED_MESSAGE_LIMIT + 1)
        except Exception:  # noqa: BLE001
            return None
        return {
            "title": str(entry.get("title") or "").strip(),
            "messages": [(str(item.get("role") or "assistant"), str(item.get("content") or "")) for item in messages],
        }

    def purge_expired_closed(self, max_age_days: int = 7) -> int:
        if max_age_days <= 0:
            raise ValueError("max_age_days must be greater than zero")
        cutoff_ms = int(
            (datetime.now(timezone.utc).timestamp() - max_age_days * 86400) * 1000.0
        )
        expired: list[tuple[str, str]] = []
        for key in self._list_keys("users/"):
            if not key.endswith("/index.json"):
                continue
            try:
                data, _etag = self._get_json(key)
            except Exception:  # noqa: BLE001
                continue
            if not isinstance(data, dict):
                continue
            owner = str(data.get("userId") or "").strip()
            if not owner:
                continue
            for entry in data.get("conversations") or []:
                if not isinstance(entry, dict):
                    continue
                if str(entry.get("status") or "").casefold() != "closed" and not bool(entry.get("closed")):
                    continue
                closed_at = entry.get("closedAt")
                if closed_at is None or _millis(closed_at) > cutoff_ms:
                    continue
                conv_id = str(entry.get("id") or "")
                if conv_id:
                    expired.append((owner, conv_id))
        removed = 0
        for owner, conv_id in expired:
            try:
                self.delete(conv_id, owner)
                removed += 1
            except (ValueError, PermissionError):
                logger.warning("could not purge expired conversation %s", conv_id)
        return removed

    # ---- search and rebuild ----------------------------------------------------

    def rebuild_index(self, user_id: str | None = None) -> dict[str, int]:
        """Rebuild the disposable SQLite index from the R2 objects."""
        target_owner = self._require_user_id(user_id) if user_id else None
        conversations_count = 0
        messages_count = 0

        if target_owner:
            index_keys = [_index_key(target_owner)]
        else:
            index_keys = [
                key for key in self._list_keys("users/") if key.endswith("/index.json")
            ]

        with self._sqlite() as connection:
            if target_owner:
                connection.execute(
                    "DELETE FROM r2_chat_conversations WHERE user_id = ?", (target_owner,)
                )
                connection.execute(
                    "DELETE FROM r2_chat_messages_fts WHERE user_id = ?", (target_owner,)
                )
            else:
                connection.execute("DELETE FROM r2_chat_conversations")
                connection.execute("DELETE FROM r2_chat_messages_fts")

        for key in index_keys:
            try:
                data, _etag = self._get_json(key)
            except Exception:  # noqa: BLE001
                logger.warning("could not read conversation index %s", key, exc_info=True)
                continue
            if not isinstance(data, dict):
                continue
            owner = str(data.get("userId") or "").strip()
            if not owner:
                continue
            entries = [entry for entry in data.get("conversations") or [] if isinstance(entry, dict)]
            for entry in entries:
                conv_id = str(entry.get("id") or "").strip()
                if not conv_id:
                    continue
                try:
                    messages = self._read_messages(conv_id)
                except Exception:  # noqa: BLE001
                    logger.warning("could not read conversation %s while rebuilding", conv_id, exc_info=True)
                    messages = []
                with self._sqlite() as connection:
                    self._upsert_summary(connection, owner, entry)
                    self._clear_fts_conversation(connection, conv_id)
                    self._insert_fts_messages(connection, owner, conv_id, messages)
                conversations_count += 1
                messages_count += len(messages)

        self._index_hydrated = True
        return {"conversations": conversations_count, "messages": messages_count}

    def search(self, user_id: str, query: str, limit: int = 20) -> list[dict[str, object]]:
        """Full-text search this person's messages using the local FTS5 index."""
        owner = self._require_user_id(user_id)
        if limit <= 0 or limit > 100:
            raise ValueError("limit must be between 1 and 100")
        tokens = re.findall(r"[^\W_]+", str(query or ""), flags=re.UNICODE)
        if not tokens:
            return []
        if not self._index_hydrated:
            self.rebuild_index()
        match = " AND ".join('"' + token.replace('"', '""') + '"' for token in tokens)
        with self._sqlite() as connection:
            rows = connection.execute(
                """
                SELECT m.conversation_id AS conversation_id,
                       c.title AS title,
                       c.updated_at AS updated_at,
                       c.updated_ms AS updated_ms,
                       c.msg_count AS msg_count,
                       snippet(r2_chat_messages_fts, 0, '[', ']', '…', 12) AS snippet
                  FROM r2_chat_messages_fts m
                  JOIN r2_chat_conversations c
                    ON c.conversation_id = m.conversation_id
                   AND c.user_id = m.user_id
                 WHERE r2_chat_messages_fts MATCH ?
                   AND m.user_id = ?
                 ORDER BY c.updated_ms DESC, bm25(r2_chat_messages_fts) ASC
                 LIMIT ?
                """,
                (match, owner, max(limit * 20, 50)),
            ).fetchall()
        results: list[dict[str, object]] = []
        seen: set[str] = set()
        for row in rows:
            conv_id = str(row["conversation_id"])
            if conv_id in seen:
                continue
            seen.add(conv_id)
            results.append(
                {
                    "conversation_id": conv_id,
                    "title": str(row["title"] or "").strip() or "New chat",
                    "snippet": str(row["snippet"] or ""),
                    "updated_at": str(row["updated_at"] or ""),
                    "updated_ms": int(row["updated_ms"] or 0),
                    "message_count": int(row["msg_count"] or 0),
                }
            )
            if len(results) >= limit:
                break
        return results
