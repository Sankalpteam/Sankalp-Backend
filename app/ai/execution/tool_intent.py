"""Conservative fail-closed check for explicitly requested external operations.

A tool intent does not authorize execution. The shared tool registry and backend
executor enforce per-user access, confirmation, and tool-side constraints.
"""
from __future__ import annotations

import re

_ACTION = re.compile(
    r"\b(?:show|list|read|fetch|get|check|search|find|lookup|look up|send|"
    r"create|delete|remove|update|edit|merge|commit|push|reply|forward|"
    r"draft|open|close|connect|disconnect|count|summarize|summarise)\b"
    r"|ತೋರಿಸು|ತೋರಿಸಿ|ಹುಡುಕು|ಹುಡುಕಿ|ಓದು|ಓದಿ|ಕಳಿಸು|ಕಳುಹಿಸು|"
    r"ಮಾಡು|ಮಾಡಿ|ಅಳಿಸು|ಡಿಲೀಟ್|ಪರಿಶೀಲಿಸು|ಕಂಡುಹಿಡಿ|ಕಳುಹಿಸಿ|"
    r"చూపించు|వెతుకు|పంపు|చదువు|తొలగించు",
    re.IGNORECASE,
)
# Plurals and the bare word "mail" matter: \bemail\b does not match "emails", and "mail" was
# not in the list at all - so "check my emails" and "send a mail to ravi" both said no tool was
# required, the model answered from memory, and the user got a guess about their inbox. The
# Kannada word ಮೇಲ್ matched and the English one did not.
_CONNECTOR = re.compile(
    r"\b(?:github|repo|repos|repository|repositories|branch|branches|commit|commits|"
    r"pull requests?|gmail|e?mails?|mailbox|inbox|zoho|instagram|calendar|web search)\b"
    r"|ಗಿಟ್.?ಹಬ್|ರೆಪೊ|ರೆಪೋ|ಬ್ರಾಂಚ್|ಇಮೇಲ್|ಮೇಲ್|ವೆಬ್.?ಸರ್ಚ್|"
    r"గిట్.?హబ్|రెపో|మెయిల్",
    re.IGNORECASE,
)


def requires_tool_result(message: str) -> bool:
    """An action on live data needs an executed tool, never an invented answer."""
    return bool(_ACTION.search(message or "") and _CONNECTOR.search(message or ""))
