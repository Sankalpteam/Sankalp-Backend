from __future__ import annotations

import logging
import os
from typing import Any

from app.channels.channel_common import (
    _enabled,
    _generate_with_history,
    channel_owner,
    split_reply,
)
from app.capabilities.connectors.store import claim_channel_inbound_event, complete_channel_inbound_event
from app.channels.telegram.service import send_message as send_telegram_message

logger = logging.getLogger("sankalpvibe.telegram.ai_reply")


async def process_telegram_update(update: dict[str, Any]) -> bool:
    """Generate and send a Telegram reply using the existing bot credentials."""
    toggle = os.getenv("INDOONE_TELEGRAM_AI_REPLY_ENABLED")
    if toggle is not None:
        if not _enabled("INDOONE_TELEGRAM_AI_REPLY_ENABLED"):
            return False
    elif not os.getenv("INDOONE_TELEGRAM_BOT_TOKEN", "").strip():
        return False

    message = update.get("message") or update.get("edited_message")
    if not isinstance(message, dict):
        return False
    chat = message.get("chat")
    if not isinstance(chat, dict):
        return False

    chat_id = str(chat.get("id") or "").strip()
    message_id = str(message.get("message_id") or "").strip()
    text = str(message.get("text") or "").strip()
    sender = message.get("from")
    sender_id = str(sender.get("id") or "").strip() if isinstance(sender, dict) else ""
    update_id = str(update.get("update_id") or "").strip()
    if not chat_id or not message_id or not text:
        return False

    dedupe_id = update_id or f"{chat_id}:{message_id}"
    event_key = f"telegram:{dedupe_id}"
    if not claim_channel_inbound_event(event_key):
        return False

    # Telegram had a hardcoded owner, so no deployment could ever point the bot at a real
    # account - which is why connectors could not work on Telegram at all. Same rule as
    # WhatsApp: only a trusted sender reaches the owner's accounts.
    owner_user_id, _trusted = channel_owner(
        "telegram", sender_id or chat_id, "INDOONE_TELEGRAM_AI_OWNER_USER_ID"
    )
    try:
        reply = await _generate_with_history(owner_user_id, "telegram", sender_id or chat_id, text)
        # A long answer is more than one message. Only the first piece used to be sent, so
        # everything past the channel's limit was lost without a trace.
        pieces = split_reply(reply)
        if not pieces:
            # The reply was a source dump and was not sent. Ask once more rather than leave the person
            # with silence; the second answer is split the same way, so a second dump is not sent either.
            from app.tools.web_research.fast_path import web_research_answer

            reply = await web_research_answer(text, force=True, user_id=owner_user_id) or reply
            pieces = split_reply(reply)
        for piece in pieces:
            await send_telegram_message(chat_id, piece, approved=True)
    except Exception:
        complete_channel_inbound_event(event_key, success=False)
        logger.exception("Telegram AI reply failed", extra={"message_id": message_id})
        return False

    complete_channel_inbound_event(event_key, success=True)
    logger.info("Telegram AI reply sent", extra={"message_id": message_id})
    return True
