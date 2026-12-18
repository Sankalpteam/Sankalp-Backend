"""Answer a web-research request in one turn, before the model can promise instead.

Reported from the app: "web research maadu jio ipo estakke listing agide" was answered with
"One moment, I will fetch the latest news" - and nothing was fetched. The user had to send
"kodu" to get an answer.

The cause is structural, not a bad model: search_web is a tool the model has to choose to
call. When it answers with a promise instead, the loop returns that text, the tool is never
run, and the promise becomes the reply. The user pays a second message for the answer the
first one should have carried.

So the search is run here, first, and the model is only asked to phrase what came back.
There is nothing left to promise.
"""

from __future__ import annotations

from app.ai.execution.request_context import conversation_instruction, now_line

import logging
import re

from app.ai.gateway.service import generate_reply
from app.ai.quality.promise import is_promise
from app.ai.execution.text_match import subject_of
from app.tools.web_research.grounding import GroundedEvidence, append_sources
from app.tools.web_research.research import format_results
from app.tools.web_research.tools import (
    SearchWebToolCall,
    execute_search_web_call,
    wants_web_research,
)

logger = logging.getLogger(__name__)

# The words that ask for the search rather than describe it. Stripped to leave the query.
_COMMAND_NOISE = re.compile(
    r"\b(web|internet|online|google|research|search|find|look\s*up|huduku|huduk|"
    r"maadu|madi|madu|kodu|helu|please|pls|for|about)\b"
    r"|ವೆಬ್|ಇಂಟರ್ನೆಟ್|ಜಾಲ|ಹುಡುಕು|ಹುಡುಕಿ|ಸಂಶೋಧನೆ|ಮಾಡು|ಮಾಡಿ|ಕೊಡು|ಹೇಳು|ಬಗ್ಗೆ",
    re.IGNORECASE,
)

# The words around the question, not the question. "ಅರ್ಥ ಆಗಲಿಲ್ಲ ಕೊಡು correct agi news en ede
# evattu latest" is a person complaining and then asking for news; the whole sentence went to the
# search engine as the query, and a search engine cannot answer that. What is left after this
# list is the part worth searching for.
_CONVERSATION_NOISE = re.compile(
    r"\b(correct|correctly|agi|agalla|agalilla|agthilla|aguthilla|antha|anthe|enu|en|ede|ide|"
    r"illa|illaa|beku|beda|nodanna|nodu|nodi|helu|kodu|hegide|hegidhe|mattu|matte|sari|"
    r"sorry|ok|okay|thanks|thank|bro|anna|dude)\b"
    r"|ಅರ್ಥ|ಆಗಲಿಲ್ಲ|ಆಗ್ಲಿಲ್ಲ|ಆಗಲ್ಲ|ಆಗ್ತಿಲ್ಲ|ಆಗುತ್ತಿಲ್ಲ|ಗೊತ್ತಿಲ್ಲ|ಗೊತ್ತು|ಸರಿ|ಇಲ್ಲ|ಏನು|ಏನ್|ಹೇಗೆ|ಹೇಗಿದೆ|"
    r"ಯಾವ|ಎಷ್ಟು|ಕೊಡಿ|ತಿಳಿಸಿ|ತಿಳಿಸು|ನೋಡು|ನೋಡಿ|ಬೇಕು|ಬೇಡ|ಮತ್ತೆ|ಅಂದ್ರೆ|ಅಂತ|ಹಾಗೆ|ಈಗ|ದಯವಿಟ್ಟು",
    re.IGNORECASE,
)

# What the model is told once the results are in hand. Every clause here is a failure that
# was seen in the app: a promise, a question back, or an answer that ignored the sources.
# The date belongs here for the same reason it belongs in every other door into the model:
# "the latest news today" answered by a model that does not know what today is comes back
# with whatever year its training data ended. This path is reached from the app, the web and
# every channel, so leaving it out would have made all of them wrong in the same way.
def _instruction(user_id: str = "") -> str:
    """The shared context, then the search-specific rules.

    The same builder every other door uses, so a research answer knows the user and the date
    for the same reason the chat does.
    """
    return f"{conversation_instruction(user_id)} {_INSTRUCTION}"


_INSTRUCTION = (
    "A web search for this message has ALREADY been run, and its results are in the "
    "document context above. Answer from those results in this one reply, in the language "
    "the user wrote in. Do not say you will look it up, do not say 'one moment', do not ask "
    "the user to confirm before answering, and do not ask a question back. If the results "
    "do not contain the answer, say plainly what they do show and what they do not."
)

_NO_RESULTS = (
    "I searched, and no source came back that answers this. I will not guess at it: "
    "if you give me a narrower question I can search again."
)


# Grammar the sentence needs and the search does not: articles, and the Kannada case
# endings that arrive glued to a word ("ಜಾಲದಲ್ಲಿ", "ಬೆಂಗಳೂರಿನಲ್ಲಿ"). Removing them keeps the
# query to the thing being asked about.
_STOPWORDS = frozenset(
    {
        "the", "a", "an", "of", "in", "on", "at", "to", "is", "are", "me", "my",
        # Kannada locatives that stand alone as a word, and what is left of them when
        # the noun before them was already taken out as command noise.
        "alli", "ralli", "nalli", "ದಲ್ಲಿ", "ಅಲ್ಲಿ", "ನಲ್ಲಿ", "ಲ್ಲಿ",
    }
)
_CASE_SUFFIXES = ("ದಲ್ಲಿ", "ನಲ್ಲಿ", "ಅಲ್ಲಿ", "ಯಲ್ಲಿ", "ಗೆ", "ಅನ್ನು", "ನ್ನು")

# "evattu" and its spellings are today, and today is a search signal rather than noise: a
# query that lost it returns last month's news. Normalised rather than deleted.
_TIME_WORDS = {
    "evattu": "today", "evatthu": "today", "ivattu": "today", "ivattina": "today",
    "ivathu": "today", "ಇವತ್ತು": "today", "ಇವತ್ತಿನ": "today", "ಇಂದು": "today",
    "ಇಂದಿನ": "today", "ninne": "yesterday", "ನಿನ್ನೆ": "yesterday",
}


def _strip_case_suffix(word: str) -> str:
    """Remove a Kannada case ending - but only when that leaves a word.

    Kannada inflects by changing the end of the noun, and a naive strip breaks the noun:
    "ಬೆಂಗಳೂರಿನಲ್ಲಿ" (in Bengaluru) became "ಬೆಂಗಳೂರಿ", which is not a word in any language, so a
    Kannada-only query searched for a string that cannot match anything. The locative forms in
    _STOPWORDS already remove the standalone ones; a token that is mostly Kannada is left
    exactly as the person wrote it.
    """

    if not word or not word.isascii():
        return word

    for suffix in _CASE_SUFFIXES:
        if word.endswith(suffix) and len(word) > len(suffix) + 1:
            return word[: -len(suffix)]
    return word


def search_query_from(message: str) -> str:
    """The query inside a research request: the words that are not the command."""
    stripped = _CONVERSATION_NOISE.sub(" ", _COMMAND_NOISE.sub(" ", message or ""))
    tokens = [
        _TIME_WORDS.get(token.casefold(), _strip_case_suffix(token))
        for token in stripped.split()
        if token.casefold() not in _STOPWORDS
    ]
    query = " ".join(tokens).strip(" ?.!,")
    return query or " ".join((message or "").split()).strip()


async def _grounded_answer(
    message: str,
    query: str,
    *,
    history: list[tuple[str, str]] | None,
    user_id: str,
) -> str | None:
    """The answer Google Search grounding wrote, or None to use our own search.

    None is the ordinary case when grounding is not available - the model is a Gemma one,
    the account is on a tier without it, or the daily grounding allowance is gone. None of
    those should cost the user their answer, so the caller falls back to the scraper.
    """

    try:
        from app.ai.gateway.gemini_service import generate_grounded_reply

        text, sources = await generate_grounded_reply(
            query,
            history=history,
            extra_system_instruction=_instruction(user_id),
        )
    except Exception as exc:
        logger.info("Google Search grounding unavailable, using our own search: %s", exc)
        return None

    answer = (text or "").strip()

    if not answer:
        return None

    if not sources:
        # No citations means it answered from memory, which is the thing this path exists to
        # prevent. Our own search is the better answer then.
        return None

    lines = [answer, "", "Sources:"]
    lines += [f"{index}. {title} - {url}" for index, (title, url) in enumerate(sources[:8], 1)]
    return "\n".join(lines)


async def web_research_answer(
    message: str,
    *,
    history: list[tuple[str, str]] | None = None,
    force: bool = False,
    user_id: str = "",
) -> str | None:
    """The grounded answer for a research request, or None when this is not one.

    ``force`` skips the gate: used when the model has already promised a lookup, which is
    its own statement that the question needs one.
    """
    if not force and not wants_web_research(message):
        return None

    query = search_query_from(message)

    if not query:
        return None

    # Google Search grounding first: it is the real index, it needs no scraper, and it
    # returns the pages it used. It is a built-in tool, so this call carries no function
    # declarations - which is why it lives here, in the research path, and not in the tool
    # loop where the two cannot be combined.
    grounded = await _grounded_answer(message, query, history=history, user_id=user_id)

    if grounded is not None:
        return grounded

    try:
        result = await execute_search_web_call(
            SearchWebToolCall(query=query, model_content={})
        )
    except Exception as exc:  # a provider outage must not become a promise either
        logger.warning("web research failed: %s", exc)
        return (
            "I tried to search and the search itself failed. That is my side, not your "
            "question - ask me again in a moment."
        )

    if result.status == "invalid_query":
        return None

    if not result.results:
        return _NO_RESULTS

    evidence = [
        GroundedEvidence(
            title=str(item.title or ""),
            url=str(item.url or ""),
            snippet=str(item.snippet or ""),
        )
        for item in result.results
    ]

    try:
        answer = await generate_reply(
            message,
            history=history,
            document_context=format_results(list(result.results)),
            extra_system_instruction=_instruction(user_id),
        )
    except Exception as exc:
        logger.warning("web research answer failed, returning the sources: %s", exc)
        answer = ""

    if not answer.strip():
        # The results block is what the model reads, not what a person is shown. Returning it
        # here is how a WhatsApp reply arrived as "<research> title: HI url: ..." with raw
        # <sub> tags in it: the model call failed, and the block went out as the answer.
        return (
            "I searched and found sources, but could not put them into an answer. "
            "Ask me again in a moment, or ask something narrower."
        )

    try:
        return append_sources(answer, evidence)
    except Exception:
        # A quality check on the phrasing must not cost the user the answer.
        return answer


async def answer_instead_of_promise(
    reply: str,
    message: str,
    *,
    history: list[tuple[str, str]] | None = None,
) -> str | None:
    """The answer a promise was standing in for, or None when the reply is not a promise.

    A reply that names another subject - the mailbox, the thread, the repository - is left
    alone: those have deterministic routers, and forcing a web search over one would answer
    the wrong question.
    """
    if not is_promise(reply):
        return None

    if subject_of(message) is not None:
        return None

    return await web_research_answer(message, history=history, force=True)
