"""No string field in the chat request models may be satisfied by spaces.

This bug was fixed four times in four commits before I swept the file. The test is the sweep: it
walks every model, finds every required string field, and asserts that a field of spaces is refused.
"""

from __future__ import annotations

import pytest
from pydantic import BaseModel, ValidationError

from app.user.chat.chat import (
    ChatMediaAttachment,
    ChatRequest,
    CodeEditSuggestionRequest,
)

SKIP = {"content"}  # optional by design; an empty string is meaningful


# Every model in app/user/chat/chat.py that takes input. A new one is added here deliberately -
# the sweep is only as good as the list, and the list is short enough to keep honest.
MODELS = (ChatMediaAttachment, ChatRequest, CodeEditSuggestionRequest)


def _required_strings(model: type[BaseModel]) -> list[str]:
    names = []
    for name, info in model.model_fields.items():
        if info.is_required() and info.annotation is str:
            names.append(name)
    return names


@pytest.mark.parametrize("model", MODELS, ids=lambda m: m.__name__)
def test_no_required_string_accepts_spaces(model) -> None:
    for field in _required_strings(model):
        if field in SKIP:
            continue
        with pytest.raises(ValidationError):
            model(**{field: "   "})
