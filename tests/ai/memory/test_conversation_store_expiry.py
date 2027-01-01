from app.ai.memory.memory_conversations import InMemoryConversationStore


def _close_conversation(store: InMemoryConversationStore, conversation_id: str) -> None:
    messages = [
        ("user" if index % 2 == 0 else "assistant", f"message-{index}")
        for index in range(50)
    ]
    store.append(conversation_id, messages, user_id="user-1")
    store.close(conversation_id, user_id="user-1")


def test_purge_expired_closed_conversation():
    store = InMemoryConversationStore()
    _close_conversation(store, "expired")
    store._conversations["expired"]["closed_at"] = "2000-01-01 00:00:00"

    assert store.purge_expired_closed(7) == 1

    assert "expired" not in store._conversations
    assert "expired" not in store._messages


def test_purge_keeps_recent_closed_conversation():
    store = InMemoryConversationStore()
    _close_conversation(store, "recent")

    assert store.purge_expired_closed(7) == 0
    assert "recent" in store._conversations
