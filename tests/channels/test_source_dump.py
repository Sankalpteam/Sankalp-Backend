"""A source dump is not an answer.

The two regexes that catch one sat in channel_common unused, so a research block reached WhatsApp,
Telegram and Instagram as the reply. These pin what the check refuses and what it lets through.
"""

from __future__ import annotations

from app.channels.channel_common import is_source_dump, split_reply

DUMP = (
    "https://en.wikipedia.org/wiki/Kannada https://www.britannica.com/topic/Kannada-language "
    "https://kannada.gov.in/history"
)
ANSWER = (
    "Kannada is a Dravidian language spoken mainly in Karnataka. "
    "See https://en.wikipedia.org/wiki/Kannada for the full history."
)
RAW = "<research> title: HI url: https://en.wikipedia.org/wiki/HI snippet: a greeting"


def test_three_links_and_no_sentence_is_a_dump() -> None:
    assert is_source_dump(DUMP) is True


def test_a_sentence_with_one_link_is_an_answer() -> None:
    assert is_source_dump(ANSWER) is False


def test_a_raw_research_block_is_a_dump() -> None:
    assert is_source_dump(RAW) is True


def test_a_plain_answer_is_not_a_dump() -> None:
    assert is_source_dump("Kannada is spoken in Karnataka.") is False


def test_a_dump_is_not_split_into_pieces() -> None:
    assert split_reply(DUMP) == []


def test_an_answer_is_split_into_pieces() -> None:
    assert split_reply(ANSWER)
