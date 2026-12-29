from __future__ import annotations

import os

LANGUAGE_RULE = "Reply in the same language and script the user's message is written in, whatever that language is."  # noqa: E501

def language_rule_line() -> str:
    return LANGUAGE_RULE

def model_backend() -> str:
    return os.environ.get("INDOONE_MODEL_BACKEND", "gemini")

def tool_limit() -> int:
    return int(os.environ.get("INDOONE_MODEL_MAX_TOOL_ROUNDS", "3"))
