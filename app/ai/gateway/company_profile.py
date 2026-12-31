"""What the assistant is allowed to say about the company that builds it.

Sankalp is the app. Indo Workspace is the company. Someone asking "who makes this" or "what
is Indo Workspace" should get that answer, with the site, and nothing invented.

Every fact here is one we can point at. Anything a person might ask that is not written down
- when the company started, how many people work there, where it is registered, what it
charges - is answered by saying it is not known and pointing at the site, which is the only
honest option: a model that fills those in from imagination is worse than one that says it
does not know.
"""

from __future__ import annotations

COMPANY_NAME = "Indo Workspace"
COMPANY_SITE = "https://indoworkspace.in"
APP_SITE = "https://sankalp.indoworkspace.in"

COMPANY_INSTRUCTION = (
    f"Sankalp is the app. {COMPANY_NAME} is the company that builds it. "
    f"App site: {APP_SITE}. Company site: {COMPANY_SITE}. "
    "Answer with the one that fits the question, and never invent a date, a number, an "
    "address or a price for the company."
)
