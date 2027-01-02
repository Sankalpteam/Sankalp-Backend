from __future__ import annotations

import json
import logging

from app.ai.memory.chat_migration import migrate_firestore_chat_to_r2
from app.ai.memory.r2_conversations import R2ConversationStore
from tests.ai.memory.fakes import FakeFirestore, FakeR2Client

OWNER = "alice@example.com"
BUCKET = "sankalp-test-bucket"


def _store(tmp_path, fake: FakeR2Client) -> R2ConversationStore:
    return R2ConversationStore(
        client=fake,
        bucket=BUCKET,
        index_path=tmp_path / "migration_index.sqlite3",
    )


def _seed_firestore() -> FakeFirestore:
    firestore = FakeFirestore()
    firestore.add(
        "conversations",
        "conv-one",
        {
            "userId": OWNER,
            "title": "Kannada chat",
            "createdAt": "2027-01-01T00:00:00Z",
            "updatedAt": "2027-01-01T00:00:05Z",
            "messageCount": 2,
            "status": "open",
        },
    )
    firestore.add(
        "conversations/conv-one/messages",
        "m1",
        {
            "role": "user",
            "content": "Hello",
            "createdAt": "2027-01-01T00:00:01Z",
            "sources": [],
        },
    )
    firestore.add(
        "conversations/conv-one/messages",
        "m2",
        {
            "role": "assistant",
            "content": "Namaskara",
            "createdAt": "2027-01-01T00:00:02Z",
            "sources": [{"title": "Example", "url": "https://example.com"}],
        },
    )
    firestore.add(
        "conversation_shares",
        "share-one",
        {
            "conversationId": "conv-one",
            "userId": OWNER,
            "createdAt": "2027-01-01T00:00:06Z",
        },
    )
    return firestore


def test_migration_writes_r2_verifies_then_deletes_firestore_and_is_rerunnable(
    tmp_path, caplog
) -> None:
    firestore = _seed_firestore()
    fake = FakeR2Client()
    store = _store(tmp_path, fake)

    with caplog.at_level(logging.INFO, logger="sankalpvibe.chat.migration"):
        summary = migrate_firestore_chat_to_r2(store, firestore=firestore)

    assert summary["found"] == 1
    assert summary["migrated"] == 1
    assert summary["failed"] == 0
    assert summary["messages"] == 2
    assert summary["deleted_conversations"] == 1
    assert summary["shares"] == 1
    assert summary["deleted_shares"] == 1

    assert firestore.ids("conversations") == []
    assert firestore.ids("conversations/conv-one/messages") == []
    assert firestore.ids("conversation_shares") == []

    index = json.loads(fake.read("users/alice@example.com/index.json"))
    assert index["conversations"][0]["title"] == "Kannada chat"
    assert index["conversations"][0]["msgCount"] == 2
    thread = store.load_thread("conv-one", OWNER)
    assert thread["messages"][1]["sources"] == [
        {"title": "Example", "url": "https://example.com"}
    ]
    assert store.shared_thread_view("share-one") is not None
    assert "shares/share-one.json" in fake.keys()
    assert "chat migration finished" in caplog.text

    # Running it again is a clean no-op and does not duplicate messages.
    again = migrate_firestore_chat_to_r2(store, firestore=firestore)
    assert again["found"] == 0
    assert again["migrated"] == 0
    assert again["failed"] == 0
    assert store.message_count("conv-one", OWNER) == 2


def test_migration_verification_failure_keeps_firestore_documents(tmp_path, monkeypatch) -> None:
    firestore = _seed_firestore()
    fake = FakeR2Client()
    store = _store(tmp_path, fake)

    original_load = store.load_thread

    def broken_load(conversation_id, user_id=None):
        loaded = original_load(conversation_id, user_id)
        loaded["messages"] = loaded["messages"][:1]
        return loaded

    monkeypatch.setattr(store, "load_thread", broken_load)
    summary = migrate_firestore_chat_to_r2(store, firestore=firestore)

    assert summary["failed"] == 1
    assert summary["migrated"] == 0
    assert summary["deleted_conversations"] == 0
    assert firestore.has("conversations", "conv-one")
    assert firestore.has("conversations/conv-one/messages", "m1")
    assert firestore.has("conversations/conv-one/messages", "m2")

    # Fixing the reader and retrying completes the move.
    monkeypatch.setattr(store, "load_thread", original_load)
    retry = migrate_firestore_chat_to_r2(store, firestore=firestore)
    assert retry["failed"] == 0
    assert retry["migrated"] == 1
    assert firestore.ids("conversations") == []


def test_rerun_after_partial_firestore_delete_keeps_complete_r2_copy(tmp_path) -> None:
    firestore = FakeFirestore()
    firestore.add(
        "conversations",
        "conv-partial",
        {
            "userId": OWNER,
            "title": "Partial delete",
            "createdAt": "2027-01-01T00:00:00Z",
            "updatedAt": "2027-01-01T00:00:05Z",
            "messageCount": 2,
        },
    )
    # Only one Firestore message is left from an interrupted earlier delete.
    firestore.add(
        "conversations/conv-partial/messages",
        "m1",
        {"role": "user", "content": "one", "createdAt": "2027-01-01T00:00:01Z"},
    )
    fake = FakeR2Client()
    store = _store(tmp_path, fake)
    store.import_thread(
        "conv-partial",
        [
            {"role": "user", "content": "one", "sources": [], "createdAt": "2027-01-01T00:00:01Z"},
            {"role": "assistant", "content": "two", "sources": [], "createdAt": "2027-01-01T00:00:02Z"},
        ],
        OWNER,
        title="Partial delete",
    )

    summary = migrate_firestore_chat_to_r2(store, firestore=firestore)

    assert summary["already_migrated"] == 1
    assert summary["failed"] == 0
    assert firestore.ids("conversations") == []
    assert store.message_count("conv-partial", OWNER) == 2


def test_migration_dry_run_changes_nothing(tmp_path) -> None:
    firestore = _seed_firestore()
    fake = FakeR2Client()
    store = _store(tmp_path, fake)

    summary = migrate_firestore_chat_to_r2(store, firestore=firestore, dry_run=True)

    assert summary["messages"] == 2
    assert fake.keys() == []
    assert firestore.has("conversations", "conv-one")
    assert firestore.has("conversations/conv-one/messages", "m1")
    assert firestore.has("conversation_shares", "share-one")
