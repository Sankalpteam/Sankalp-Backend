"""A Sankalp share link pasted into a message is read, not guessed at.

The model cannot fetch a URL, so a pasted share link used to arrive as an address and nothing
else. These tests pin what the reader does with one: find it, read the thread behind it from our
own store, and say plainly when the link resolves to nothing.
"""

from __future__ import annotations

from app.ai.memory.memory_conversations import InMemoryConversationStore
from app.user.chat.shared_link import (
    MAX_LINKS,
    share_ids_in,
    shared_conversation_context,
)


class FakeStore(InMemoryConversationStore):
    """An in-memory store with the share views the test asks for."""

    def __init__(self, threads: dict[str, dict[str, object]]) -> None:
        super().__init__()
        self._threads = threads
        self.asked: list[str] = []

    def shared_thread_view(self, share_id: str):
        self.asked.append(share_id)
        return self._threads.get(share_id)


def test_a_link_with_no_share_id_finds_nothing():
    assert share_ids_in("what is the weather today") == []
    assert share_ids_in("") == []


def test_a_share_link_is_found():
    assert share_ids_in("read this https://x.test/share/abc123 please") == ["abc123"]


def test_the_same_link_twice_is_read_once():
    message = "https://x.test/share/abc https://x.test/share/abc"
    assert share_ids_in(message) == ["abc"]


def test_only_sankalp_shaped_links_are_taken():
    # A link to somewhere else is not ours to fetch, and is left alone.
    assert share_ids_in("https://example.com/article/123") == []


def test_no_link_means_no_context():
    assert shared_conversation_context("just a question", store=FakeStore({})) == ""


def test_a_shared_thread_becomes_text_the_model_can_read():
    store = FakeStore(
        {
            "abc": {
                "title": "Bengaluru weather",
                "messages": [
                    ("user", "What is the weather in Bengaluru?"),
                    ("assistant", "It is 24°C with light rain."),
                ],
            }
        }
    )

    context = shared_conversation_context("summarise https://x.test/share/abc", store=store)

    assert "Bengaluru weather" in context
    assert "What is the weather in Bengaluru?" in context
    assert "It is 24°C with light rain." in context
    assert "User:" in context and "Sankalp:" in context


def test_a_withdrawn_link_is_named_rather_than_ignored():
    context = shared_conversation_context(
        "what is this https://x.test/share/gone", store=FakeStore({})
    )

    assert "does not point to a conversation" in context


def test_an_empty_shared_thread_says_so():
    store = FakeStore({"empty": {"title": "Nothing yet", "messages": []}})

    context = shared_conversation_context("https://x.test/share/empty", store=store)

    assert "no messages yet" in context


def test_a_long_thread_is_cut_at_the_end_not_the_start():
    long_answer = "A" * 20_000
    store = FakeStore(
        {
            "big": {
                "title": "Long one",
                "messages": [("user", "the question that matters"), ("assistant", long_answer)],
            }
        }
    )

    context = shared_conversation_context("https://x.test/share/big", store=store)

    assert len(context) < 20_000
    assert context.startswith("Shared Sankalp conversation")
    assert "the question that matters" in context


def test_only_a_few_links_are_read():
    message = " ".join(f"https://x.test/share/id{n}" for n in range(MAX_LINKS + 3))
    store = FakeStore({})

    shared_conversation_context(message, store=store)

    assert len(store.asked) == MAX_LINKS
