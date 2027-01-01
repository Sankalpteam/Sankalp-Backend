"""Three holes found by a deep audit: an unbounded public page, and two in the feed reader.

The share page is public, unauthenticated and was unlimited - a long thread cost the
server whatever it cost. The feed reader parsed untrusted XML with the stdlib parser and
opened whatever scheme a source named.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.ai.memory.conversation_store import SHARED_MESSAGE_LIMIT
from app.ai.memory.memory_conversations import InMemoryConversationStore
from app.main import app


@pytest.fixture()
def store(monkeypatch):
    from app.user.chat import conversations

    in_memory = InMemoryConversationStore()
    monkeypatch.setattr(conversations, "_store", in_memory)
    return in_memory


def _long_thread(store: InMemoryConversationStore, count: int) -> str:
    from uuid import uuid4

    # A unique thread per call: the store keeps what earlier runs wrote, and a fixed id
    # made the second run of this file see twice the messages.
    conversation = f"share-cap-{uuid4().hex}"
    store.append(conversation, [("user", "first")], user_id="owner-cap")
    store.append(
        conversation,
        [(("user" if index % 2 else "assistant"), f"message {index}") for index in range(count)],
        user_id="owner-cap",
    )
    store.rename(conversation, "A long thread", user_id="owner-cap")
    return store.create_share(conversation, user_id="owner-cap")


def test_the_public_page_does_not_render_an_unbounded_thread(store) -> None:
    share_id = _long_thread(store, SHARED_MESSAGE_LIMIT + 10)

    body = TestClient(app).get(f"/share/{share_id}").text

    assert body.count('class="bubble') <= SHARED_MESSAGE_LIMIT
    assert f"Showing the last {SHARED_MESSAGE_LIMIT} messages" in body


def test_the_json_view_is_capped_too(store) -> None:
    share_id = _long_thread(store, SHARED_MESSAGE_LIMIT + 10)

    payload = TestClient(app).get(f"/api/chat/shared/{share_id}").json()

    assert len(payload["messages"]) <= SHARED_MESSAGE_LIMIT


def test_a_short_thread_is_not_cut(store) -> None:
    share_id = _long_thread(store, 5)

    body = TestClient(app).get(f"/share/{share_id}").text

    assert "Showing the last" not in body
    assert body.count('class="bubble') == 6
