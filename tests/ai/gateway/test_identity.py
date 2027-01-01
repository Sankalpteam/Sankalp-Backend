"""The assistant's name, pinned where the answer actually comes from.

If someone asks "who are you", the reply is produced from the system instruction - not from
whatever the model saw during training. So the instruction is the thing worth a test: it has
to name the product, and it has to stop naming the one it replaced.
"""

from pathlib import Path

from app.ai.gateway.ai_rules import ANSWER_SYSTEM_INSTRUCTION, TOOL_SYSTEM_INSTRUCTION, script_hint
from app.ai.gateway.company_profile import APP_SITE, COMPANY_INSTRUCTION, COMPANY_SITE

VOICE_SOURCE = Path(__file__).resolve().parents[3] / "app" / "user" / "vibe" / "vibe.py"


def test_the_answer_path_names_the_assistant() -> None:
    assert ANSWER_SYSTEM_INSTRUCTION.startswith("You are Sankalp.")
    assert "If asked who you are" in ANSWER_SYSTEM_INSTRUCTION
    assert "say Sankalp." in ANSWER_SYSTEM_INSTRUCTION
    assert "105B" not in ANSWER_SYSTEM_INSTRUCTION


def test_the_tool_path_carries_the_same_identity() -> None:
    # A message that needs no tool is answered by the tool path too, so it must not be the
    # path that forgets who it is.
    assert ANSWER_SYSTEM_INSTRUCTION in TOOL_SYSTEM_INSTRUCTION


def test_no_instruction_still_names_the_old_product() -> None:
    for instruction in (ANSWER_SYSTEM_INSTRUCTION, TOOL_SYSTEM_INSTRUCTION):
        assert "Indoone" not in instruction


def test_the_voice_experience_is_sankalp_vibe() -> None:
    source = VOICE_SOURCE.read_text(encoding="utf-8")

    assert "called Sankalp Vibe in the Sankalp app" in source
    assert "Indoone" not in source


def test_the_identity_is_not_left_to_the_model() -> None:
    # The old instruction said "say Indoone AI". The new one names Sankalp and says nothing
    # about an AI suffix, which is the naming decision: the product is Sankalp.
    assert "Sankalp AI" not in ANSWER_SYSTEM_INSTRUCTION


def test_the_company_behind_the_app_is_named() -> None:
    # "who makes this" has an answer, and it is not left to the model's imagination.
    assert "Indo Workspace" in ANSWER_SYSTEM_INSTRUCTION
    assert COMPANY_SITE in ANSWER_SYSTEM_INSTRUCTION
    assert APP_SITE in ANSWER_SYSTEM_INSTRUCTION


def test_the_company_block_forbids_inventing_details() -> None:
    assert "never invent a date, a number, an" in COMPANY_INSTRUCTION


def test_a_romanized_message_gets_the_script_line() -> None:
    hint = script_hint("hello evattina news check maadu")

    assert "Kannada" in hint
    assert "in its own script" in hint


def test_an_english_message_gets_no_script_line() -> None:
    assert script_hint("what is the capital of India") == ""


def test_a_native_script_message_gets_no_script_line() -> None:
    assert script_hint("ಭಾರತದ ರಾಜಧಾನಿ ಯಾವುದು") == ""
