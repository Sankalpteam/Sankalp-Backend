"""The AI model registry and the default-model setting.

A model is one folder under app/ai/models/ plus one line in ``MODELS`` below.
The folder holds its client, model id, API key variable name and price.
No other module names a model id; they read it from here.

Set ``INDOONE_DEFAULT_MODEL`` to a name in the registry (for example ``gemini``
or ``sarvam``) to pick the default. An unknown name raises at start-up; it never
falls back to another model silently.
"""

from __future__ import annotations

import os
from typing import Any

from app.ai.models import gemini, sarvam
from app.ai.models.gemini import client as gemini_client
from app.ai.models.sarvam import client as sarvam_client

DEFAULT_MODEL_ENV = "INDOONE_DEFAULT_MODEL"
FALLBACK_DEFAULT = "gemini"


class UnknownModelError(ValueError, RuntimeError):
    """A configured model name is not present in the registry."""


MODELS: dict[str, dict[str, Any]] = {
    "gemini": {
        "client": gemini_client,
        "model_id": gemini.MODEL_ID,
        "key_env": gemini.API_KEY_ENV,
        "price": gemini.PRICE,
    },
    "sarvam": {
        "client": sarvam_client,
        "model_id": sarvam.MODEL_ID,
        "key_env": sarvam.API_KEY_ENV,
        "price": sarvam.PRICE,
    },
}

# Alias with a descriptive name for readers outside this module.
REGISTRY = MODELS


def _unknown(name: str) -> UnknownModelError:
    choices = ", ".join(sorted(MODELS))
    return UnknownModelError(
        f"Unknown AI model {name!r}; choose one of: {choices}"
    )


def get_model(name: str) -> dict[str, Any]:
    """Return the registry entry for one model name."""

    key = str(name or "").strip().casefold()
    if key not in MODELS:
        raise _unknown(name)
    return MODELS[key]


def get(name: str) -> dict[str, Any]:
    """Short alias for :func:`get_model`."""

    return get_model(name)


def model_id(name: str) -> str:
    """The model id declared by one model folder."""

    return str(get_model(name)["model_id"])


def key_env(name: str) -> str:
    """The API-key environment variable name declared by one model folder."""

    return str(get_model(name)["key_env"])


def price(name: str) -> dict[str, float]:
    """The list price, in US dollars per one million tokens."""

    return dict(get_model(name)["price"])


def model_env(name: str) -> str:
    """The per-provider model override variable, when the folder declares one."""

    client = get_model(name)["client"]
    return str(getattr(client, "MODEL_ENV", "") or "")


def tool_model_env(name: str) -> str:
    """The per-provider tool-model override variable, when declared."""

    client = get_model(name)["client"]
    return str(getattr(client, "TOOL_MODEL_ENV", "") or "")


def configured_model_id(name: str) -> str:
    """The model id in use: the per-provider env override, else the registry id."""

    override_env = model_env(name)
    override = os.getenv(override_env, "").strip() if override_env else ""
    return override or model_id(name)


def default_model() -> str:
    """The default model name from ``INDOONE_DEFAULT_MODEL``.

    An unset or empty value keeps the existing default, ``gemini``. Any other
    value must name a model in the registry; an unknown name raises a clear
    error instead of a silent fallback.
    """

    raw = os.getenv(DEFAULT_MODEL_ENV, "").strip()
    if not raw:
        return FALLBACK_DEFAULT

    name = raw.casefold()
    if name not in MODELS:
        choices = ", ".join(sorted(MODELS))
        raise UnknownModelError(
            f"{DEFAULT_MODEL_ENV}={raw!r} is not a registered model; "
            f"choose one of: {choices}"
        )
    return name


def validate_default_model() -> str:
    """Check the default-model setting at start-up and return the chosen name."""

    return default_model()


# Map the default prices into the observability price table lookup.
def price_for_model_id(model: str) -> dict[str, float] | None:
    """Return a registered model's price by its model id, if one is known."""

    for entry in MODELS.values():
        if str(entry["model_id"]) == str(model):
            return dict(entry["price"])
    return None
