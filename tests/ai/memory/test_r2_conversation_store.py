from __future__ import annotations

import gzip
import json

import pytest

from app.ai.memory.conversation_store import ConversationStore
from app.ai.memory.memory_conversations import InMemoryConversationStore
from app.ai.memory.r2_conversations import R2ConversationStore
from tests.ai.memory.fakes import FakeR2Client

OWNER = "alice@example.com"
OTHER = "bob@example.com"
BUCKET = "sankalp-test-bucket"


def _store(tmp_path, fake: FakeR2Client | None = None) -> tuple[R2ConversationStore, FakeR2Client]:
    fake = fake or FakeR2Client()
    store = R2ConversationStore(
        client=fake,
        bucket=BUCKET,
        index_path=tmp_path / "chat_index.sqlite3",
    )
    return store, fake


def _lines(data: bytes) -> list[dict]:
    return [json.loads(line) for line in data.decode("utf-8").splitlines() if line.strip()]


def test_append_list_read_use_r2_layout_and_keep_sources(tmp_path) -> None:
    store, fake = _store(tmp_path)
    sources = [{"title": "Example", "url": "https://example.com/a"}]

    store.append(
        "conv-1",
        [("user", "Hello"), ("assistant", "Namaskara")],
        user_id=OWNER,
        sources=sources,
    )
    store.append("conv-1", [("user", "How are you?")], user_id=OWNER)

    index_key = "users/alice@example.com/index.json"
    tail_key = "conv/conv-1/tail.ndjson"
    assert set(fake.keys()) == {index_key, tail_key}

    index = json.loads(fake.read(index_key))
    entry = index["conversations"][0]
    assert entry["id"] == "conv-1"
    assert entry["title"] == "Hello"
    assert entry["msgCount"] == 3
    assert entry["segCount"] == 0
    assert entry["lastSnippet"] == "How are you?"
    assert entry["updatedAt"]

    tail = _lines(fake.read(tail_key))
    assert [item["role"] for item in tail] == ["user", "assistant", "user"]
    assert tail[1]["content"] == "Namaskara"
    assert tail[1]["sources"] == sources
    assert tail[0]["sources"] == []
    assert all(item["createdAt"] for item in tail)

    thread = store.load_thread("conv-1", user_id=OWNER)
    assert thread["id"] == "conv-1"
    assert thread["title"] == "Hello"
    assert thread["messages"][1]["sources"] == sources
    assert [message["content"] for message in thread["messages"]] == [
        "Hello",
        "Namaskara",
        "How are you?",
    ]
    assert store.recent("conv-1", user_id=OWNER) == [
        ("user", "Hello"),
        ("assistant", "Namaskara"),
        ("user", "How are you?"),
    ]

    listed = store.list_for_user(OWNER)
    assert listed == [
        {
            "conversation_id": "conv-1",
            "status": "open",
            "title": "Hello",
            "message_count": 3,
            "created_at": entry["createdAt"],
            "updated_at": entry["updatedAt"],
            "closed_at": None,
            "updated_ms": listed[0]["updated_ms"],
        }
    ]
    assert listed[0]["updated_ms"] > 0

    index_writes = [call for call in fake.put_calls if call["Key"] == index_key]
    assert index_writes[0]["IfNoneMatch"] == "*"
    assert index_writes[1]["IfMatch"] is not None


def test_index_update_retries_after_etag_conflict(tmp_path) -> None:
    store, fake = _store(tmp_path)
    index_key = "users/alice@example.com/index.json"
    store.append("conv-1", [("user", "one")], user_id=OWNER)

    fake.conflict_once.add(index_key)
    store.append("conv-1", [("assistant", "two")], user_id=OWNER)

    assert store.message_count("conv-1", user_id=OWNER) == 2
    assert fake.conflict_once == set()
    index_writes = [call for call in fake.put_calls if call["Key"] == index_key]
    assert any(call["IfMatch"] is not None for call in index_writes)


def test_rollover_seals_gzip_segments_and_reads_in_order(tmp_path) -> None:
    store, fake = _store(tmp_path)
    first = [("user" if index % 2 == 0 else "assistant", f"m-{index}") for index in range(105)]
    store.append("conv-roll", first, user_id=OWNER)

    segment_key = "conv/conv-roll/seg-0001.ndjson.gz"
    tail_key = "conv/conv-roll/tail.ndjson"
    assert fake.keys("conv/conv-roll/seg-") == [segment_key]
    segment = _lines(gzip.decompress(fake.read(segment_key)))
    tail = _lines(fake.read(tail_key))
    assert len(segment) == 100
    assert len(tail) == 5
    assert segment[0]["content"] == "m-0"
    assert tail[-1]["content"] == "m-104"

    more = [("user" if index % 2 == 0 else "assistant", f"m-{index}") for index in range(105, 205)]
    store.append("conv-roll", more, user_id=OWNER)
    assert fake.keys("conv/conv-roll/seg-") == [
        "conv/conv-roll/seg-0001.ndjson.gz",
        "conv/conv-roll/seg-0002.ndjson.gz",
    ]
    assert len(_lines(fake.read(tail_key))) == 5
    assert store.message_count("conv-roll", user_id=OWNER) == 205
    entry = store.conversation_meta("conv-roll", OWNER)
    assert entry is not None and entry["segCount"] == 2
    history = store.recent("conv-roll", user_id=OWNER)
    assert len(history) == 205
    assert history[0] == first[0]
    assert history[-1] == more[-1]


def test_delete_removes_r2_objects_index_and_share(tmp_path) -> None:
    store, fake = _store(tmp_path)
    store.append("conv-delete", [("user", "secret")], user_id=OWNER)
    share_id = store.create_share("conv-delete", user_id=OWNER)
    assert store.shared_thread(share_id) == [("user", "secret")]

    store.delete("conv-delete", user_id=OWNER)

    assert fake.keys("conv/conv-delete/") == []
    assert fake.keys("shares/") == []
    assert store.list_for_user(OWNER) == []
    assert store.shared_thread(share_id) is None
    with pytest.raises(ValueError, match="not found"):
        store.load_thread("conv-delete", user_id=OWNER)


def test_search_uses_fts5_and_rebuilds_from_r2(tmp_path) -> None:
    store, fake = _store(tmp_path)
    store.append(
        "conv-coffee",
        [("user", "Tell me about Kannada filter coffee"), ("assistant", "It is strong and milky.")],
        user_id=OWNER,
    )
    store.append(
        "conv-other",
        [("user", "Explain the monsoon")],
        user_id=OWNER,
    )
    store.append("conv-bob", [("user", "coffee in another account")], user_id=OTHER)

    hits = store.search(OWNER, "coffee")
    assert [hit["conversation_id"] for hit in hits] == ["conv-coffee"]
    assert "coffee" in str(hits[0]["snippet"]).lower()
    assert store.search(OWNER, "monsoon")[0]["conversation_id"] == "conv-other"
    assert store.search(OWNER, "   ") == []

    # A fresh server process has no SQLite index at all: it rebuilds from R2.
    fresh = R2ConversationStore(
        client=fake,
        bucket=BUCKET,
        index_path=tmp_path / "fresh_index.sqlite3",
    )
    rebuilt = fresh.rebuild_index()
    assert rebuilt["conversations"] == 3
    assert rebuilt["messages"] == 4
    assert [hit["conversation_id"] for hit in fresh.search(OWNER, "coffee")] == ["conv-coffee"]
    assert {
        row["conversation_id"] for row in fresh.list_for_user(OWNER)
    } == {"conv-coffee", "conv-other"}


def test_ownership_checks_and_conversation_lifecycle(tmp_path) -> None:
    store, _fake = _store(tmp_path)
    store.append("conv-1", [("user", "private")], user_id=OWNER)

    with pytest.raises(PermissionError, match="another user"):
        store.load_thread("conv-1", user_id=OTHER)
    with pytest.raises(PermissionError, match="another user"):
        store.close("conv-1", user_id=OTHER)

    assert store.rename("conv-1", "  Branch   cleanup  ", user_id=OWNER) == "Branch cleanup"
    store.close("conv-1", user_id=OWNER)
    assert store.is_closed("conv-1", user_id=OWNER) is True
    with pytest.raises(ValueError, match="closed"):
        store.append("conv-1", [("user", "again")], user_id=OWNER)

    store.import_thread(
        "conv-keep",
        [
            {"role": "user", "content": "one", "sources": [], "createdAt": "2027-01-01T00:00:00Z"},
            {"role": "assistant", "content": "two", "sources": [], "createdAt": "2027-01-01T00:00:01Z"},
            {"role": "user", "content": "three", "sources": [], "createdAt": "2027-01-01T00:00:02Z"},
        ],
        OWNER,
    )
    assert store.truncate("conv-keep", 2, user_id=OWNER) == 1
    assert store.recent("conv-keep", user_id=OWNER) == [("user", "one"), ("assistant", "two")]


def test_factory_uses_r2_when_configured_and_stays_in_memory_without_it(tmp_path, monkeypatch) -> None:
    fake = FakeR2Client()
    monkeypatch.setenv("INDOONE_CONVERSATION_DB", str(tmp_path / "factory_index.sqlite3"))
    monkeypatch.setenv("R2_ACCOUNT_ID", "account")
    monkeypatch.setenv("R2_BUCKET", BUCKET)
    monkeypatch.setenv("R2_ACCESS_KEY_ID", "key-id")
    monkeypatch.setenv("R2_SECRET_ACCESS_KEY", "secret-value")
    monkeypatch.setattr("app.storage.r2.r2_client", lambda: fake)

    store = ConversationStore()
    assert isinstance(store, R2ConversationStore)
    store.append("conv-factory", [("user", "from factory")], user_id=OWNER)
    assert "conv/conv-factory/tail.ndjson" in fake.keys()

    for name in ("R2_ACCOUNT_ID", "R2_BUCKET", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert isinstance(ConversationStore(), InMemoryConversationStore)

    monkeypatch.setenv("R2_BUCKET", BUCKET)
    with pytest.raises(RuntimeError, match="partly configured"):
        ConversationStore()
