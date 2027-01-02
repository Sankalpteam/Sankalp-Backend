"""One-way, re-runnable migration of Firestore chat history into Cloudflare R2.

The migration reads every document in the Firestore ``conversations`` collection and its
``messages`` subcollection, replaces the conversation in R2, verifies the stored message
count, and only then deletes the Firestore documents. Share links in
``conversation_shares`` move to small R2 share objects and are deleted after verification.

Running it again is safe: conversations already gone from Firestore are skipped, and a
partially deleted Firestore conversation never overwrites a complete copy already in R2.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("sankalpvibe.chat.migration")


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
                from datetime import timezone

                value = value.replace(tzinfo=timezone.utc)
            return str(value.isoformat()).replace("+00:00", "Z")
        except Exception:  # noqa: BLE001
            return ""
    if hasattr(value, "timestamp"):
        try:
            from datetime import datetime, timezone

            return datetime.fromtimestamp(float(value.timestamp()), tz=timezone.utc).isoformat(
                timespec="milliseconds"
            ).replace("+00:00", "Z")
        except Exception:  # noqa: BLE001
            return ""
    return str(value).strip()


def _sources(value: Any) -> list[dict[str, str]]:
    items = value if isinstance(value, list) else []
    out: list[dict[str, str]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        if url:
            out.append({"title": str(item.get("title") or "").strip(), "url": url})
    return out


def _stream(collection: Any) -> list[Any]:
    try:
        return list(collection.stream())
    except Exception:  # noqa: BLE001 - an absent collection has no documents
        return []


def _doc_id(doc: Any) -> str:
    return str(getattr(doc, "id", "") or "").strip()


def _doc_data(doc: Any) -> dict[str, Any]:
    try:
        data = doc.to_dict()
    except Exception:  # noqa: BLE001
        return {}
    return data if isinstance(data, dict) else {}


def _child_messages(doc: Any) -> list[Any]:
    collection = doc.collection("messages")
    try:
        return list(collection.order_by("createdAt").stream())
    except Exception:  # noqa: BLE001 - fall back to an unordered read
        return _stream(collection)


def _delete_doc(doc: Any) -> None:
    reference = getattr(doc, "reference", None)
    if reference is not None and hasattr(reference, "delete"):
        reference.delete()
        return
    delete = getattr(doc, "delete", None)
    if callable(delete):
        delete()
        return
    raise RuntimeError("Firestore document cannot be deleted")


def _normalize_messages(doc: Any, data: dict[str, Any]) -> tuple[list[dict[str, Any]], list[Any]]:
    message_docs = _child_messages(doc)
    fallback_stamp = _iso(data.get("createdAt")) or _iso(data.get("updatedAt"))
    messages: list[dict[str, Any]] = []
    for message_doc in message_docs:
        raw = _doc_data(message_doc)
        content = str(raw.get("content") or "").strip()
        if not content:
            continue
        role = str(raw.get("role") or "assistant").strip()
        if role not in {"user", "assistant"}:
            role = "assistant"
        messages.append(
            {
                "role": role,
                "content": content,
                "sources": _sources(raw.get("sources")),
                "createdAt": _iso(raw.get("createdAt")) or fallback_stamp,
            }
        )
    return messages, message_docs


def migrate_firestore_chat_to_r2(
    store: Any,
    firestore: Any | None = None,
    *,
    logger: logging.Logger | None = None,
    dry_run: bool = False,
) -> dict[str, int]:
    """Move Firestore conversations and shares into R2, verify, then delete.

    ``store`` is an R2ConversationStore (or a compatible test double). Returns counts of
    what happened. Secrets are never logged.
    """
    log = logger or globals()["logger"]

    if firestore is None:
        from app.user.integrations.token_store import firestore_client

        firestore = firestore_client()

    summary = {
        "found": 0,
        "migrated": 0,
        "already_migrated": 0,
        "failed": 0,
        "messages": 0,
        "deleted_conversations": 0,
        "shares": 0,
        "deleted_shares": 0,
    }

    conversation_docs = _stream(firestore.collection("conversations"))
    summary["found"] = len(conversation_docs)
    log.info("chat migration: found %d Firestore conversations", len(conversation_docs))

    for doc in conversation_docs:
        conversation_id = _doc_id(doc)
        data = _doc_data(doc)
        owner = str(data.get("userId") or "").strip()
        if not conversation_id or not owner:
            summary["failed"] += 1
            log.error(
                "chat migration: skipping conversation %s because id or owner is missing",
                conversation_id or "<no id>",
            )
            continue

        messages, message_docs = _normalize_messages(doc, data)
        metadata_count = int(data.get("messageCount") or 0)
        if metadata_count and metadata_count != len(messages):
            log.warning(
                "chat migration: %s metadata says %d messages, Firestore holds %d; using the actual count",
                conversation_id,
                metadata_count,
                len(messages),
            )

        if dry_run:
            log.info(
                "chat migration: dry-run would move conversation %s for %s (%d messages)",
                conversation_id,
                owner,
                len(messages),
            )
            summary["messages"] += len(messages)
            continue

        try:
            existing = store.conversation_meta(conversation_id, owner)
            existing_count = int(existing.get("msgCount") or 0) if existing else 0
            if existing is not None and existing_count > len(messages):
                # A previous run may have written and verified the complete thread, then
                # deleted only some Firestore message documents before failing. Keep the
                # complete R2 copy and finish removing the Firestore leftovers.
                stored = store.load_thread(conversation_id, owner)
                if len(stored.get("messages") or []) != existing_count:
                    raise RuntimeError(
                        f"existing R2 copy has {existing_count} indexed messages but "
                        f"{len(stored.get('messages') or [])} stored"
                    )
                for message_doc in message_docs:
                    _delete_doc(message_doc)
                _delete_doc(doc)
                summary["already_migrated"] += 1
                summary["deleted_conversations"] += 1
                log.info(
                    "chat migration: %s already complete in R2 (%d messages); removed remaining Firestore docs",
                    conversation_id,
                    existing_count,
                )
                continue

            status = (
                "closed"
                if bool(data.get("closed")) or str(data.get("status") or "").casefold() == "closed"
                else "open"
            )
            store.import_thread(
                conversation_id,
                messages,
                owner,
                title=str(data.get("title") or "").strip() or None,
                created_at=data.get("createdAt"),
                updated_at=data.get("updatedAt"),
                status=status,
                closed_at=data.get("closedAt"),
            )

            meta = store.conversation_meta(conversation_id, owner)
            loaded = store.load_thread(conversation_id, owner)
            stored_count = len(loaded.get("messages") or [])
            if (
                meta is None
                or stored_count != len(messages)
                or int(meta.get("msgCount") or -1) != len(messages)
                or int(meta.get("segCount") or 0) < 0
            ):
                raise RuntimeError(
                    f"R2 verification failed: expected {len(messages)} messages, "
                    f"stored {stored_count}, index {meta}"
                )

            for message_doc in message_docs:
                _delete_doc(message_doc)
            _delete_doc(doc)

            summary["migrated"] += 1
            summary["messages"] += len(messages)
            summary["deleted_conversations"] += 1
            log.info(
                "chat migration: moved conversation %s for %s (%d messages, %d segments) and deleted Firestore docs",
                conversation_id,
                owner,
                len(messages),
                int(meta.get("segCount") or 0),
            )
        except Exception as error:  # noqa: BLE001 - one bad thread must not stop the rest
            summary["failed"] += 1
            log.error("chat migration: conversation %s failed: %s", conversation_id, error)

    # Share links: move the small share id -> conversation mapping and delete the Firestore doc.
    try:
        share_docs = _stream(firestore.collection("conversation_shares"))
    except Exception:  # noqa: BLE001
        share_docs = []
    for share_doc in share_docs:
        share_id = _doc_id(share_doc)
        data = _doc_data(share_doc)
        conversation_id = str(data.get("conversationId") or "").strip()
        owner = str(data.get("userId") or "").strip()
        if not share_id or not conversation_id or not owner:
            summary["failed"] += 1
            log.error("chat migration: skipping share %s because its fields are incomplete", share_id or "<no id>")
            continue
        if dry_run:
            log.info("chat migration: dry-run would move share %s", share_id)
            continue
        try:
            if store.conversation_meta(conversation_id, owner) is None:
                log.warning(
                    "chat migration: share %s points at conversation %s which is not in R2; keeping the Firestore share",
                    share_id,
                    conversation_id,
                )
                continue
            store.import_share(share_id, conversation_id, owner, data.get("createdAt"))
            stored_share = store.share_meta(share_id)
            if not stored_share or str(stored_share.get("conversationId") or "") != conversation_id:
                raise RuntimeError("R2 share verification failed")
            _delete_doc(share_doc)
            summary["shares"] += 1
            summary["deleted_shares"] += 1
            log.info("chat migration: moved share %s for conversation %s", share_id, conversation_id)
        except Exception as error:  # noqa: BLE001
            summary["failed"] += 1
            log.error("chat migration: share %s failed: %s", share_id, error)

    log.info(
        "chat migration finished: found=%d migrated=%d already_migrated=%d failed=%d "
        "messages=%d deleted_conversations=%d shares=%d deleted_shares=%d",
        summary["found"],
        summary["migrated"],
        summary["already_migrated"],
        summary["failed"],
        summary["messages"],
        summary["deleted_conversations"],
        summary["shares"],
        summary["deleted_shares"],
    )
    return summary
