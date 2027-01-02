"""Grounding helpers for evidence-backed Sankalp responses."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from app.ai.quality.answer_quality import assess_answer
from app.ai.quality.source_headings import SOURCE_HEADINGS


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class GroundedEvidence:
    """Evidence supplied to the model and the user-facing source list."""

    title: str
    url: str
    snippet: str = ""


@dataclass(frozen=True)
class GroundingQuality:
    """Deterministic evidence-consistency checks for grounded answers."""

    passed: bool
    reason: str = ""


_FACT_RE = re.compile(r"(?<![A-Za-z0-9])(?:\d+(?:[.,]\d+)?%?|\d{4})(?![A-Za-z0-9])")
_URL_RE = re.compile(r"https?://[^\s)]+", flags=re.IGNORECASE)


def build_grounded_prompt_instruction() -> str:
    """Return a compact instruction that prioritizes supplied evidence."""

    return (
        "<grounding>\n"
        "Use the supplied knowledge and research evidence when relevant. "
        "Synthesize all relevant evidence into one coherent answer; do not give "
        "separate source-by-source answers. Do not invent facts, sources, URLs, "
        "or details that are not supported by the conversation or supplied evidence. "
        "Use precise dates, quantities, percentages, and statistics only when they "
        "are supported by the supplied evidence; otherwise qualify the uncertainty "
        "or omit the precise value. "
        "When evidence is missing or conflicting, state the disagreement clearly "
        "instead of silently choosing one source.\n"
        "</grounding>"
    )


def assess_grounding(answer: str, evidence: list[GroundedEvidence]) -> GroundingQuality:
    """Check numeric anchors and source URLs against supplied evidence.

    Search snippets are incomplete, so an unmatched numeric anchor is a weak
    warning rather than definitive proof of a false claim. The evaluator can
    still flag it; production response handling must not turn that advisory into
    an HTTP 503. URLs in the answer can be checked deterministically and remain
    a hard validation failure when they were not returned by the search tool.
    """

    cleaned = answer.strip()
    if not cleaned or not evidence:
        return GroundingQuality(True)

    answer_body = re.split(
        r"\n\s*(?:"
        + "|".join(re.escape(heading) for heading in sorted(SOURCE_HEADINGS, key=len, reverse=True))
        + r")[ \t]*:[ \t]*",
        cleaned,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    evidence_urls = {item.url.strip().rstrip(".,;:") for item in evidence if item.url.strip()}
    # Validate URLs first so an unrelated URL cannot slip through merely because
    # a numeric mismatch was also detected in the same answer.
    for url in _URL_RE.findall(answer_body):
        normalized = url.rstrip(".,;:")
        if normalized not in evidence_urls:
            return GroundingQuality(False, "unsupported_source_url")

    evidence_text = "\n".join(
        f"{item.title}\n{item.snippet}" for item in evidence if item.title.strip() or item.snippet.strip()
    )
    evidence_facts = {item.casefold() for item in _FACT_RE.findall(evidence_text)}
    unsupported_facts = [
        item for item in _FACT_RE.findall(answer_body) if item.casefold() not in evidence_facts
    ]
    if unsupported_facts:
        return GroundingQuality(False, "unsupported_concrete_fact")

    return GroundingQuality(True)


_SOURCES_HEADER = re.compile(
    r"(?im)^[ \t]*(?:"
    + "|".join(re.escape(heading) for heading in sorted(SOURCE_HEADINGS, key=len, reverse=True))
    + r")[ \t]*:[ \t]*$"
)
_MARKDOWN_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^\s)]+)\)")
_BARE_URL = re.compile(r"(https?://\S+)")


def _source_from_line(line: str) -> GroundedEvidence | None:
    raw = line.strip()

    if not raw:
        return None

    # A list marker is not part of the title: "1.", "1)", "-", "*" or a bullet.
    raw = re.sub(r"^(?:\d+[.)]|[-*•])\s+", "", raw).strip()

    markdown = _MARKDOWN_LINK.search(raw)

    if markdown:
        url = markdown.group(2).rstrip(".,;:")
        title = markdown.group(1).strip()

        if url:
            return GroundedEvidence(title or url, url)

    urls = _BARE_URL.findall(raw)

    if not urls:
        return None

    url = urls[-1].rstrip(".,;:")
    title = raw[: raw.rfind(url)].strip()
    title = re.sub(r"[\s—–\-:|]+", " ", title).strip()

    if not title:
        title = url

    return GroundedEvidence(title, url)


def _split_sources_tail(answer: str) -> tuple[str, str] | None:
    """Split at the last Sources header, so a malformed footer cannot hide a real one."""

    cleaned = answer.strip()

    if not cleaned:
        return None

    headers = list(_SOURCES_HEADER.finditer(cleaned))

    if not headers:
        return None

    last = headers[-1]
    return cleaned[: last.start()].rstrip(), cleaned[last.end():].strip()


def extract_sources(answer: str) -> list[GroundedEvidence]:
    """Extract the source list for clients that render source cards.

    The deterministic footer is the primary shape, but a model may write bullets, a
    markdown link or a bare URL under its Sources heading. All of those are real
    citations the person can open, so all of them are kept.
    """

    tail = _split_sources_tail(answer)

    if tail is None:
        return []

    sources: list[GroundedEvidence] = []
    seen: set[str] = set()

    for line in tail[1].splitlines():
        item = _source_from_line(line)

        if item is None or not item.url or item.url in seen:
            continue

        seen.add(item.url)
        sources.append(item)

    return sources


def append_sources(answer: str, evidence: list[GroundedEvidence]) -> str:
    """Validate response quality, reject ungrounded URLs, and append source attribution."""

    cleaned = answer.strip()
    quality = assess_answer("", cleaned)
    if not quality.passed:
        raise RuntimeError(f"model answer failed quality checks: {quality.reason}")

    unique: list[GroundedEvidence] = []
    seen: set[str] = set()
    for item in evidence:
        key = item.url.strip()
        if not key or key in seen:
            continue
        seen.add(key)
        unique.append(item)

    grounding = assess_grounding(cleaned, unique)
    if not grounding.passed:
        if grounding.reason == "unsupported_source_url":
            raise RuntimeError(f"model answer failed grounding checks: {grounding.reason}")
        # A lexical mismatch against short snippets is not proof the claim is false.
        # Keep the chat available, retain the verified source list, and log the
        # advisory; the prompt already asks the model to avoid unsupported precision.
        logger.warning("research grounding advisory: %s", grounding.reason)

    if not unique:
        return cleaned

    lines = [cleaned, "", "Sources:"]
    for index, item in enumerate(unique, start=1):
        title = item.title.strip() or item.url.strip()
        lines.append(f"{index}. {title} — {item.url.strip()}")
    return "\n".join(lines)


def split_grounded_sources(answer: str) -> tuple[str, list[GroundedEvidence]]:
    """Split a Sources footer for chat clients; keep the answer if it cannot be parsed."""

    tail = _split_sources_tail(answer)

    if tail is None:
        return answer, []

    cleaned = answer.strip()
    sources = extract_sources(cleaned)

    return tail[0], sources
