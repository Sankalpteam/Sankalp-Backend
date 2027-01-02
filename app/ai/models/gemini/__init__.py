"""Gemini model folder: settings and client."""

from app.ai.models.gemini.config import (
    API_KEY_ENV,
    MODEL_ENV,
    MODEL_ID,
    PRICE,
    TOOL_MODEL_ENV,
)
from app.ai.models.gemini import client
from app.ai.models.gemini.client import (
    BUSY_MESSAGE,
    ModelBusyError,
    generate_gemini_function_call_reply,
    generate_gemini_reply,
    generate_grounded_reply,
    run_with_provider_fallback,
    stream_gemini_reply,
)

__all__ = [
    "API_KEY_ENV",
    "BUSY_MESSAGE",
    "MODEL_ENV",
    "MODEL_ID",
    "ModelBusyError",
    "PRICE",
    "TOOL_MODEL_ENV",
    "client",
    "generate_gemini_function_call_reply",
    "generate_gemini_reply",
    "generate_grounded_reply",
    "run_with_provider_fallback",
    "stream_gemini_reply",
]
