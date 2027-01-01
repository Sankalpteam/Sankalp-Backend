"""The two lines every model call needs, wherever the message came from.

A message can arrive from the Android app, the web app, WhatsApp, Telegram or
Instagram. The instruction that goes with it should not depend on which: the same
user, the same clock, the same connected accounts.

Both lines used to be built inside `app/api/chat/chat.py`, which was fine while the
chat endpoint was the only caller. The channel webhooks called the model directly, so
a message on WhatsApp was answered with no date and no statement about the user's
accounts - and a model with no date answers a date question from its training memory,
and a model with no statement about connected accounts answers "I don't have access".

Keeping one copy here is what stops the two paths from drifting again.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.capabilities.connectors.store import list_memories

_IST = timezone(timedelta(hours=5, minutes=30))


def user_name_line(user_id: str, full_name: str = "") -> str:
    """What the model should know about the person, or "" when nothing is known.

    It used to send the name and nothing else. The profile also holds a nickname, a profession and a
    default language, and all three change the answer: a student asking about a laptop is a different
    question from a working engineer asking about one, and a Kannada default means the answer should
    be Kannada.

    Only these four fields. Everything else stored about a person stays out of the request.
    """
    normalized = str(user_id or "").strip()
    if not normalized:
        return ""
    try:
        rows = list_memories(normalized, limit=40)
    except Exception:
        return ""

    found: dict[str, str] = {}
    for row in rows:
        key = str(row.get("key") or "").strip().casefold()
        if key not in {"name", "nickname", "profession", "default_language", "language"}:
            continue
        value = " ".join(str(row.get("value") or "").split()).strip()
        if value and key not in found:
            found[key] = value[:60]

    parts: list[str] = []
    name = " ".join(str(full_name or "").split()).strip()
    if name:
        parts.append(f"The user's name is {name}.")
    if found.get("nickname") and found["nickname"] != name:
        parts.append(f"They go by {found['nickname']}.")
    if found.get("profession"):
        parts.append(f"Their profession is {found['profession']}.")

    language = found.get("default_language") or found.get("language") or ""
    if language:
        # Worded as a preference, not a rule. Saying "their default language is Kannada" next to a rule
        # that says "answer in the language of the message" gave the model two orders, and it followed
        # the wrong one: English questions were answered in Kannada.
        parts.append(
            f"They prefer {language} when you have no other signal. "
            f"The language of their message always wins over this."
        )

    return " ".join(parts)


def language_rule_line() -> str:
    """Answer in the script the question was asked in.

    Not the default language - the question's. Someone whose default is Kannada may still type English
    and should get English back; someone typing Kannada should never get a reply in English letters.
    Without this line the model mixes them, which reads as a machine rather than an assistant.
    """
    return (
        "Reply in the same language and script the user's message is written in, whatever "
        "that language is. Kannada question -> Kannada script. English question -> English. "
        "Kanglish (Kannada words in English letters) -> English letters. Any other language -> "
        "that same language and script. "
        "This rule overrides any stated default language. Never mix scripts in one answer."
    )


def format_rule_line() -> str:
    """How to write an answer that contains a list, and how to act on many things at once.

    Two things the model was getting wrong, both visible in the same conversation. A list of
    twenty-two branches came back as one paragraph with the numbers run together, which nobody can
    read. And "delete all branches except main" deleted exactly one branch and reported success,
    because the tool takes one branch per call and nothing told it to repeat.
    """
    from app.ai.gateway.provider_policy import model_tools_enabled

    if not model_tools_enabled():
        return (
            "When the answer contains a list of things, write it as a numbered list with one item "
            "per line. Never run the numbers together in a paragraph."
        )
    return (
        "When the answer contains a list of things - branches, repositories, files, messages - write "
        "it as a numbered list with one item per line. Never run the numbers together in a paragraph. "
        "When an instruction applies to several items, perform it for every one of them, not just the "
        "first, and say how many you did."
    )


def now_line() -> str:
    """One short line giving today's date and time in IST.

    Without it the model answers a date question from its training memory, which is
    years out of date. The line is built per request from the server clock.
    """

    now = datetime.now(_IST)
    return f"Today is {now:%Y-%m-%d} ({now:%A}), {now:%H:%M} IST."


def conversation_instruction(user_id: str, full_name: str = "") -> str:
    """The instruction that goes with any message, from any surface.

    One function, called by every door into the model: the app's blocking chat, the web's
    stream, the channel handler behind WhatsApp, Telegram and Instagram, and the
    web-research fast path.

    It exists because the three lines used to be assembled at each door. Four copies of the
    same three lines is four chances to leave one out, and one of them was left out: the
    stream answered "Today is Wednesday, May 22, 2024" while the app answered correctly, and
    the research path had no date at all. The date is the line a model cannot recover from
    its training memory, which is why its absence showed up as a wrong answer rather than as
    a missing one.
    """
    from app.ai.execution.account_context import accounts_instruction

    return " ".join(
        line
        for line in (
            user_name_line(user_id, full_name),
            language_rule_line(),
            format_rule_line(),
            now_line(),
            accounts_instruction(user_id),
        )
        if line
    )
