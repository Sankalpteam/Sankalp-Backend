"""Conversation history.

Chat history lives in Cloudflare R2 whenever the R2 credentials are configured. Firestore
keeps only login tokens. Without R2 credentials the factory returns the in-memory store,
which is what the tests use.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

# How much of a thread a share link renders. A conversation is unbounded; a public
# page that renders all of it is a way to make the server spend memory on request.
SHARED_MESSAGE_LIMIT = 500

logger = logging.getLogger("sankalpvibe.chat")

DEFAULT_DB_PATH = Path(os.getenv("INDOONE_CONVERSATION_DB", "data/indoone_conversations.sqlite3"))
DEFAULT_MAX_MESSAGES: int | None = None


class ConversationStore:
    """Conversation history with strict user ownership.

    R2 is the chat store whenever the R2 environment variables are set. Firestore is
    never used for chat. Without R2 (for example in the test suite) the factory returns
    the in-memory store.
    """

    def __new__(cls, db_path: Path = DEFAULT_DB_PATH, max_messages: int | None = DEFAULT_MAX_MESSAGES):
        from app.storage.r2 import r2_configured, r2_partially_configured

        if r2_configured():
            from app.ai.memory.r2_conversations import R2ConversationStore

            return R2ConversationStore(max_messages=max_messages)

        if r2_partially_configured():
            from app.storage.r2 import missing_r2_settings

            missing = missing_r2_settings()
            logger.error(
                "Chat storage is Cloudflare R2 but it is only partly configured; missing: %s",
                ", ".join(missing),
            )
            raise RuntimeError(
                "Cloudflare R2 is only partly configured for chat storage; missing: "
                + ", ".join(missing)
            )

        # No R2 credentials: keep chat in memory. Firestore holds only login tokens.
        from app.ai.memory.memory_conversations import InMemoryConversationStore

        return InMemoryConversationStore(max_messages=max_messages)
