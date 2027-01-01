import pytest

from app.ai.memory.memory_conversations import InMemoryConversationStore

OWNER = "user-one"
OTHER = "user-two"


def test_conversation_history_is_ordered() -> None:
    store = InMemoryConversationStore()
    store.append("c1", [("user", "Hello"), ("assistant", "Namaskara")], user_id=OWNER)

    assert store.recent("c1", user_id=OWNER) == [("user", "Hello"), ("assistant", "Namaskara")]


def test_recent_history_is_bounded() -> None:
    store = InMemoryConversationStore(max_messages=2)
    store.append(
        "c1",
        [("user", "one"), ("assistant", "two"), ("user", "three"), ("assistant", "four")],
        user_id=OWNER,
    )
    assert store.recent("c1", user_id=OWNER) == [("user", "three"), ("assistant", "four")]


def test_default_history_has_no_message_cap() -> None:
    store = InMemoryConversationStore()
    rows = [("user" if index % 2 == 0 else "assistant", f"message-{index}") for index in range(60)]
    store.append("c1", rows, user_id=OWNER)

    assert store.message_count("c1", user_id=OWNER) == 60
    assert store.is_closed("c1", user_id=OWNER) is False
    assert store.recent("c1", user_id=OWNER) == rows


def test_conversation_closes_at_message_limit() -> None:
    store = InMemoryConversationStore(max_messages=4)
    store.append("c1", [("user", "one"), ("assistant", "two"), ("user", "three")], user_id=OWNER)
    assert store.is_closed("c1", user_id=OWNER) is False
    store.append("c1", [("assistant", "four")], user_id=OWNER)
    assert store.message_count("c1", user_id=OWNER) == 4
    assert store.is_closed("c1", user_id=OWNER) is True
    with pytest.raises(ValueError, match="closed"):
        store.append("c1", [("user", "five")], user_id=OWNER)


def test_invalid_messages_are_rejected() -> None:
    store = InMemoryConversationStore()
    with pytest.raises(ValueError, match="role"):
        store.append("c1", [("system", "bad")], user_id=OWNER)
    with pytest.raises(ValueError, match="content"):
        store.append("c1", [("user", "   ")], user_id=OWNER)


def test_cross_user_access_is_rejected() -> None:
    store = InMemoryConversationStore()
    store.append("c1", [("user", "private")], user_id=OWNER)
    with pytest.raises(PermissionError, match="another user"):
        store.recent("c1", user_id=OTHER)


def test_ownerless_legacy_record_is_rejected() -> None:
    store = InMemoryConversationStore()
    store._conversations["legacy"] = {
        "conversation_id": "legacy",
        "user_id": None,
        "status": "open",
        "title": "",
        "created_at": "2026-01-01 00:00:00",
        "updated_at": "2026-01-01 00:00:00",
        "closed_at": None,
    }
    store._messages["legacy"] = [("user", "private")]

    with pytest.raises(PermissionError, match="owner metadata"):
        store.recent("legacy", user_id=OWNER)
