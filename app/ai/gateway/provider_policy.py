"""One provider-selection policy shared by chat, tools, and app channels.

Gemini is the only selected primary backend. Sarvam is a secondary service called
by the gateway's controlled fallback; selecting 'sarvam', 'local', or 'azure' as
INDOONE_MODEL_BACKEND must *not* silently enable a different execution path.
Provider credentials and model versions are configured separately.
"""
from __future__ import annotations

import os

PRIMARY_BACKEND = "gemini"
FALLBACK_PROVIDER = "sarvam"


def configured_backend() -> str:
    """Return the normalized operator choice without inventing a fallback.

    An explicit INDOONE_MODEL_BACKEND value is honoured as before (including an
    empty value). When it is unset, the default model from the registry decides.
    """
    if "INDOONE_MODEL_BACKEND" in os.environ:
        return os.getenv("INDOONE_MODEL_BACKEND", "").strip().casefold()

    from app.ai.models import registry

    return registry.default_model()


def chat_provider() -> str:
    """The chat provider: INDOONE_CHAT_PROVIDER when set, else the default model."""
    explicit = os.getenv("INDOONE_CHAT_PROVIDER", "").strip().casefold()
    if explicit:
        return explicit

    from app.ai.models import registry

    return registry.default_model()


def chat_gemini_enabled() -> bool:
    """INDOONE_CHAT_PROVIDER=sarvam sends the chat answer to Sarvam, and keeps the key.

    Speech transcription and the chat answer both read GEMINI_API_KEY, so clearing the key to
    stop the chat also stopped voice input. This switch turns the chat side off alone; set it
    back to gemini (or leave it empty) and the default model answers again.
    """
    return chat_provider() != "sarvam"


def is_primary_backend_enabled() -> bool:
    """The same fail-closed check for API, agent tool loop, and app channels."""
    backend = configured_backend()
    if "INDOONE_MODEL_BACKEND" not in os.environ:
        explicit_chat = os.getenv("INDOONE_CHAT_PROVIDER", "").strip().casefold()
        if explicit_chat:
            return explicit_chat == PRIMARY_BACKEND
    return backend == PRIMARY_BACKEND and chat_gemini_enabled()


# The nine tools that always work for the model: calculator, the checked festival
# calendar, the clock, unit and date maths, finance, weather, public web research and
# reading a public web link. The connected apps (Gmail, Zoho, GitHub, Instagram,
# coding, MCP) stay behind INDOONE_MODEL_TOOLS_ENABLED.
CORE_MODEL_TOOL_NAMES = frozenset(
    {
        "calculator",
        "festival_lookup",
        "current_time",
        "unit_convert",
        "date_calc",
        "finance_calc",
        "weather",
        "search_web",
        "web_fetch_page",
    }
)
# Used internally by the answer check; never a user capability.
_INTERNAL_MODEL_TOOL_NAMES = frozenset({"no_tool"})


def model_tools_enabled() -> bool:
    """Whether the model may be offered the connected-app and plugin tools.

    The calculator, festival calendar and web research tools are separate core
    tools and stay on. The plugin section still fetches Gmail, Zoho and GitHub
    directly from the server, with no model call and no token cost. Turn this on
    only when a later plan and a startup credit approve the plugin tools again.
    """
    return os.getenv("INDOONE_MODEL_TOOLS_ENABLED", "false").strip().casefold() in {
        "1", "true", "yes", "on",
    }


def model_tool_allowed(name: str) -> bool:
    """Whether a tool name may run in the model loop under the current switch."""
    return model_tools_enabled() or str(name or "").strip() in CORE_MODEL_TOOL_NAMES


def model_declarations_allowed(declarations: object) -> bool:
    """Whether these declarations may be sent when plugin tools are off."""
    if model_tools_enabled():
        return True
    if not isinstance(declarations, list):
        return False
    names = {
        str(item.get("name") or "")
        for item in declarations
        if isinstance(item, dict)
    }
    if not names or "" in names:
        return False
    return names <= (CORE_MODEL_TOOL_NAMES | _INTERNAL_MODEL_TOOL_NAMES)
