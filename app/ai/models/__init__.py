"""One folder per AI model, and the registry that selects the default."""

from app.ai.models import registry

__all__ = ["registry"]
