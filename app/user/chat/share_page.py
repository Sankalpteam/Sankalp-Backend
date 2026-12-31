"""The page a share link opens.

Rendered on the server, not in the browser: the transcript is already in the database, and
a fetch-then-render page would need JavaScript to show text that was known before the
response was written. This way the page works with scripting off, has no bundle to
download, and shows the whole thread in the first paint.

Read-only by construction: there is no input, no form and no write path anywhere in this
module.
"""

from __future__ import annotations

import html
import re

_TITLE_LIMIT = 90

# Fenced code first, because nothing inside a fence should be touched by the inline rules.
_FENCE = re.compile(r"```([A-Za-z0-9_+-]*)\n(.*?)```", re.DOTALL)
_INLINE_CODE = re.compile(r"`([^`\n]+)`")
_BOLD = re.compile(r"\*\*([^*\n]+)\*\*")
_LINK = re.compile(r"\[([^\]\n]+)\]\((https?://[^\s)]+)\)")
_BARE_URL = re.compile(r"(?<![\"(])(https?://[^\s<>\"]+)")


def _inline(text: str) -> str:
    """Inline markdown, applied to text that is ALREADY escaped.

    Order matters: a link's label may contain bold, but a URL must never be re-formatted
    into something clickable twice.
    """
    escaped = html.escape(text, quote=False)

    # The href is escaped with quotes as well. html.escape(..., quote=False) leaves a double
    # quote alone, and a URL containing one closed the attribute: "https://a.com/x"onmouseover="
    # became a real event handler on a page anyone can open. A share link is public, so this
    # was reachable by anyone who could get a message into a thread.
    escaped = _LINK.sub(
        lambda match: (
            f'<a href="{html.escape(match.group(2), quote=True)}"'
            ' rel="noopener noreferrer nofollow" target="_blank">'
            f"{match.group(1)}</a>"
        ),
        escaped,
    )
    # Protect existing links from bare-url wrapping
    protected: list[str] = []
    def _protect(m: re.Match) -> str:
        protected.append(m.group(0))
        return f"__LINK_{len(protected) - 1}__"
    escaped = re.sub(r'<a href="[^"]*">.*?</a>', _protect, escaped)

    escaped = _INLINE_CODE.sub(r"<code>\1</code>", escaped)
    escaped = _BOLD.sub(r"<strong>\1</strong>", escaped)
    escaped = _BARE_URL.sub(
        lambda match: (
            f'<a href="{html.escape(match.group(1), quote=True)}"'
            ' rel="noopener noreferrer nofollow" target="_blank">'
            f"{match.group(1)}</a>"
        ),
        escaped,
    )
    for i, orig in enumerate(protected):
        escaped = escaped.replace(f"__LINK_{i}__", orig)

    return escaped.replace("\n", "<br/>")


def render_body(text: str) -> str:
    """A message body as HTML: code blocks preserved, everything else escaped."""
    parts: list[str] = []
    cursor = 0

    for match in _FENCE.finditer(text or ""):
        before = (text or "")[cursor : match.start()]

        if before.strip():
            parts.append(f'<div class="text">{_inline(before.strip())}</div>')

        language = match.group(1).strip()
        code = html.escape(match.group(2).rstrip("\n"), quote=False)
        label = f'<div class="code-label">{html.escape(language)}</div>' if language else ""
        parts.append(f'<div class="code">{label}<pre><code>{code}</code></pre></div>')
        cursor = match.end()

    tail = (text or "")[cursor:]

    if tail.strip():
        parts.append(f'<div class="text">{_inline(tail.strip())}</div>')

    return "".join(parts) or '<div class="text"></div>'


_STYLE = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body {
  margin: 0; padding: 0 16px 48px;
  background: #FAF9FC; color: #242129;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Noto Sans Kannada", sans-serif;
  line-height: 1.55;
}
.banner {
  position: sticky; top: 0; z-index: 2;
  display: flex; align-items: center; justify-content: space-between; gap: 12px;
  margin: 0 -16px 18px; padding: 10px 16px;
  background: rgba(250, 249, 252, .92); backdrop-filter: blur(6px);
  border-bottom: 1px solid #E5E0ED;
  font-size: 13px; color: #6B6478;
}
.banner a {
  flex: none; padding: 7px 14px; border-radius: 999px;
  background: #703BE2; color: #fff; text-decoration: none; font-weight: 600; font-size: 13px;
}
main { max-width: 720px; margin: 0 auto; }
h1 { font-size: 19px; line-height: 1.3; margin: 2px 0 18px; word-break: break-word; }
.brand { font-size: 12px; font-weight: 700; letter-spacing: .04em; color: #703BE2; text-transform: uppercase; margin: 4px 0 6px; }
.row { display: flex; margin-bottom: 10px; }
.row.user { justify-content: flex-end; }
.bubble {
  max-width: 88%; padding: 10px 13px; border-radius: 14px;
  background: #fff; border: 1px solid #E5E0ED;
}
.row.user .bubble { background: #F4F2FF; border-color: #DED6F6; }
.who { font-size: 11px; color: #6B6478; margin-bottom: 4px; }
.text { font-size: 14px; word-wrap: break-word; overflow-wrap: anywhere; }
.text a { color: #5E2DD2; }
code { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 13px; }
.text code { background: #F1EEF8; padding: 1px 5px; border-radius: 5px; }
.code { margin: 8px 0; border: 1px solid #E5E0ED; border-radius: 10px; overflow: hidden; background: #fff; }
.code-label { font-size: 11px; color: #6B6478; padding: 5px 10px; background: #F7F5FB; border-bottom: 1px solid #E5E0ED; }
.code pre { margin: 0; padding: 10px 12px; overflow-x: auto; }
.empty { color: #6B6478; font-size: 14px; }
.footer { max-width: 720px; margin: 26px auto 0; font-size: 12px; color: #8B8497; text-align: center; }
"""


def _page(title: str, inner: str, summary: str = "", canonical: str = "") -> str:
    """The shell every shared page is drawn in.

    A link that only looks right in a browser is half a link. Two other readers matter here:

    A messaging app fetches the page to build the card that shows under the link - its title,
    a line of the conversation, the site name. Without Open Graph tags that card is a bare URL.

    An assistant fetches the page when someone pastes the link and asks what is in it. It reads
    the HTML and the description; it has no way to guess what the page is for. The description
    and the Open Graph block are how the page says so.

    noindex stays: a shared conversation should not turn up in a search result. It does not stop
    a direct fetch, which is what both of those readers do.
    """
    safe_title = html.escape(title)
    safe_summary = html.escape(summary or "A conversation shared from Sankalp.")
    safe_url = html.escape(canonical) if canonical else ""

    og_url = f'<meta property="og:url" content="{safe_url}"/>' if safe_url else ""

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<meta name="robots" content="noindex, nofollow"/>
<title>{safe_title}</title>
<meta name="description" content="{safe_summary}"/>
{og_url}
<meta property="og:type" content="article"/>
<meta property="og:site_name" content="Sankalp"/>
<meta property="og:title" content="{safe_title}"/>
<meta property="og:description" content="{safe_summary}"/>
<meta name="twitter:card" content="summary"/>
<meta name="twitter:title" content="{safe_title}"/>
<meta name="twitter:description" content="{safe_summary}"/>
<style>{_STYLE}</style>
</head>
<body>
<div class="banner">
  <span>Shared conversation • Read only</span>
  <a href="https://sankalp.indoworkspace.in" rel="noopener">Try Sankalp</a>
</div>
<main>
{inner}
</main>
<p class="footer">This is a read-only copy of a conversation.</p>
</body>
</html>"""


def _summary(question: str, answer: str, limit: int = 200) -> str:
    """One line describing the conversation, for a preview card and for a reader.

    The question first, because it says what the conversation is about; the answer follows if
    there is room. Whitespace is collapsed - a card that gets the first line of a code block
    reads as nothing at all.
    """
    def clean(value: str) -> str:
        return " ".join((value or "").split())

    parts = [part for part in (clean(question), clean(answer)) if part]

    if not parts:
        return "A conversation shared from Sankalp."

    joined = " — ".join(parts)

    return joined if len(joined) <= limit else joined[: limit - 1].rstrip() + "…"


def render_share_page(title: str, messages: list[tuple[str, str]]) -> str:
    """The transcript page. Nothing here accepts input."""
    from app.ai.memory.conversation_store import SHARED_MESSAGE_LIMIT

    heading = (title or "").strip() or "Shared conversation"
    heading = heading[:_TITLE_LIMIT]

    # The store reads one more than the limit so the page can say it was cut, rather than
    # quietly showing a thread that looks complete and is not.
    truncated = len(messages) > SHARED_MESSAGE_LIMIT

    if truncated:
        messages = messages[-SHARED_MESSAGE_LIMIT:]

    if not messages:
        inner = (
            f'<div class="brand">Sankalp</div><h1>{html.escape(heading)}</h1>'
            '<p class="empty">This conversation has no messages yet.</p>'
        )

        return _page(f"{heading} — Sankalp", inner)

    rows: list[str] = []

    for role, content in messages:
        is_user = role == "user"
        who = "You" if is_user else "Sankalp"
        rows.append(
            f'<div class="row {"user" if is_user else "ai"}">'
            f'<div class="bubble"><div class="who">{who}</div>{render_body(content)}</div>'
            f"</div>"
        )

    note = (
        f'<p class="empty">Showing the last {SHARED_MESSAGE_LIMIT} messages of this '
        "conversation.</p>"
        if truncated
        else ""
    )

    inner = (
        f'<div class="brand">Sankalp</div><h1>{html.escape(heading)}</h1>'
        + note
        + "".join(rows)
    )

    # What a preview card shows, and what an assistant reads first: the opening question and
    # the start of the answer, cut to something a card can hold.
    first_question = next((content for role, content in messages if role == "user"), "")
    first_answer = next((content for role, content in messages if role != "user"), "")
    summary = _summary(first_question, first_answer)

    return _page(f"{heading} — Sankalp", inner, summary=summary)


def render_not_found() -> str:
    """The page for a link that does not exist, and for one that has been withdrawn.

    Deliberately the same answer for both: telling a stranger which of the two it is would
    say whether a share id ever existed.
    """
    inner = (
        "<h1>Chat not found or link has expired</h1>"
        '<p class="empty">This link does not point to a shared conversation. '
        "It may have been withdrawn by the person who created it.</p>"
    )

    return _page("Chat not found — Sankalp", inner)
