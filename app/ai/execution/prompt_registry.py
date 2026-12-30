"""Which system instruction is running, and how to go back without a deploy.

A prompt is code. Changing it changes behaviour as much as changing a tool does, and until now
the only way back from a bad change was a revert and a redeploy - ten minutes during which every
user gets the worse answer.

Three things here.

**A version per prompt.** The instruction carries a stable id, so a turn can record which one
produced it. Without that, a regression cannot be attributed: the answer got worse, and nothing
says whether the model changed, the tools changed or the words did.

**A file that overrides the code.** `data/prompts/active.json` names the version in force. It is
read on each turn, so writing a different id rolls the prompt back on the next message - no
deploy, no restart. This is deliberately a file and not a table: it is read constantly and
written rarely, and a file survives a database that is having a bad day.

**A failure that does not take the service down.** A missing or malformed override falls back to
the code's own version and says so in the log. A rollback file that breaks the chat would be
worse than the prompt it was meant to fix.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path

logger = logging.getLogger("sankalp.prompts")

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_OVERRIDE_PATH = Path(
    os.getenv("SANKALP_PROMPT_OVERRIDE", str(_PROJECT_ROOT / "data" / "prompts" / "active.json"))
)

# Bump this when the wording in ai_rules changes. The id is what the trace records.
CURRENT_PROMPT_VERSION = "tools-2026-12-a"


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _code_version() -> str:
    """The version of the prompt the code is holding, derived from its text.

    It used to be a hand-bumped constant with a comment saying "bump this when the wording in
    ai_rules changes". The wording changed twice in one day and the constant did not, so two
    different prompts recorded the same version - and the trace exists to tell them apart. A
    digest cannot be forgotten.
    """
    from app.ai.gateway.ai_rules import tool_system_instruction

    return f"{CURRENT_PROMPT_VERSION}-{_digest(tool_system_instruction())}"


def active_version() -> str:
    """The version in force: the override when it is readable, the code's own otherwise."""
    try:
        raw = _OVERRIDE_PATH.read_text(encoding="utf-8")
        payload = json.loads(raw)
        version = str(payload.get("version") or "").strip()
        if version:
            return version
        logger.warning("prompt override has no version; using %s", _code_version())
    except FileNotFoundError:
        pass
    except Exception:
        logger.warning(
            "prompt override could not be read; using %s", _code_version(), exc_info=True
        )
    return _code_version()


def instruction_with_version(base: str, extra: str = "") -> tuple[str, str]:
    """The instruction to send, and the version that produced it.

    The version id is appended as a short line rather than woven into the wording: the model
    treats it as a label, and a test can assert it is present without matching prose.
    """
    from app.ai.gateway.ai_rules import tool_system_instruction
    from app.ai.gateway.provider_policy import model_tools_enabled

    if not model_tools_enabled():
        base = tool_system_instruction()

    version = active_version()
    parts = [base.strip(), f"Prompt version: {version}."]
    if extra.strip():
        parts.append(extra.strip())
    return "\n\n".join(part for part in parts if part), version


def tool_instruction_with_version(extra: str = "") -> tuple[str, str]:
    """The tool-loop instruction, without repeating the answer rules.

    The Gemini request prepends ANSWER_SYSTEM_INSTRUCTION itself. The tool loop
    takes only the tool rules, its version and the per-turn context here, so the
    answer rules are sent once instead of twice.
    """
    from app.ai.gateway.ai_rules import tool_rules_instruction

    version = active_version()
    parts = [tool_rules_instruction().strip(), f"Prompt version: {version}."]
    if extra.strip():
        parts.append(extra.strip())
    return "\n\n".join(part for part in parts if part), version


def rollback_to(version: str) -> None:
    """Write the override. The next turn uses it; nothing is restarted."""
    clean = str(version or "").strip()
    if not clean:
        raise ValueError("a version id is required")
    _OVERRIDE_PATH.parent.mkdir(parents=True, exist_ok=True)
    _OVERRIDE_PATH.write_text(
        json.dumps({"version": clean, "digest": _digest(clean)}, indent=2) + "\n",
        encoding="utf-8",
    )
    logger.warning("prompt rolled back to %s", clean)


def clear_rollback() -> None:
    """Drop the override, so the code's own version is in force again."""
    try:
        _OVERRIDE_PATH.unlink()
    except FileNotFoundError:
        return
    logger.warning("prompt override cleared; back to %s", CURRENT_PROMPT_VERSION)
