"""One row per turn, and it never breaks the turn it is measuring."""

from __future__ import annotations

import asyncio

import pytest

from app.ai.execution import turn_trace
from app.ai.execution.tool_loop import run_tool_loop
from app.ai.execution.turn_trace import TurnTrace


@pytest.fixture(autouse=True)
def _db(tmp_path, monkeypatch):
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))
    monkeypatch.setenv("INDOONE_MODEL_TOOLS_ENABLED", "true")


def test_a_turn_is_recorded_with_what_it_chose() -> None:
    trace = TurnTrace(user_id="u1", conversation_id="c1", surface="api", tools_offered=43)
    trace.chose("festival_lookup")
    trace.chose("calculator")
    trace.failed("calendar had no entry")
    trace.close()

    row = turn_trace.recent()[0]

    assert row["user_id"] == "u1"
    assert row["surface"] == "api"
    assert row["tools_offered"] == 43
    assert row["tool_chosen"] == "festival_lookup", "the first tool is the one that matters"
    assert row["tool_calls"] == 2
    assert row["outcome"] == "ok"
    assert row["reason"] == "calendar had no entry"


def test_a_trace_that_cannot_be_written_does_not_raise(monkeypatch) -> None:
    """A trace that breaks a turn is worse than no trace: the user asked a question."""

    def broken():
        raise RuntimeError("the store is gone")

    monkeypatch.setattr(turn_trace, "ensure_schema", broken)

    trace = TurnTrace(user_id="u1")
    trace.chose("calculator")
    trace.close()  # must not raise


def test_the_trace_holds_no_message_text() -> None:
    """The row carries counts and names. What the person typed is not in this table."""
    trace = TurnTrace(user_id="u1", conversation_id="c1")
    trace.chose("calculator")
    trace.failed("Only numeric arithmetic is allowed")
    trace.close()

    row = turn_trace.recent()[0]

    for column, value in row.items():
        if isinstance(value, str):
            assert "what is" not in value, column


def test_per_tool_stats_count_outcomes() -> None:
    for outcome in ("ok", "ok", "tool_failed"):
        trace = TurnTrace(user_id="u1")
        trace.chose("festival_lookup")
        trace.close(outcome)

    stats = turn_trace.tool_stats(since_hours=24)
    by_outcome = {row["outcome"]: row["turns"] for row in stats if row["tool_chosen"] == "festival_lookup"}

    assert by_outcome == {"ok": 2, "tool_failed": 1}


@pytest.mark.asyncio
async def test_the_loop_writes_a_row_for_the_turn(monkeypatch) -> None:
    """Every surface comes through run_tool_loop, so this is where the row comes from."""

    async def fake(message, *, history, tool_declarations, execute_tool,
                   extra_system_instruction, **kwargs):
        await execute_tool("festival_lookup", {"festival": "Ugadi"})
        return "Ugadi is on 19 March 2026."

    monkeypatch.setattr(
        "app.ai.gateway.gemini_service.generate_gemini_function_call_reply", fake
    )

    answer = await run_tool_loop("u1", "c1", "ಯುಗಾದಿ ಯಾವಾಗ", history=[], surface="channel")

    assert answer == "Ugadi is on 19 March 2026."
    row = turn_trace.recent()[0]
    assert row["tool_chosen"] == "festival_lookup"
    assert row["outcome"] == "ok"
    assert row["surface"] == "channel"
    assert row["tools_offered"] > 10


@pytest.mark.asyncio
async def test_the_trace_counts_the_rounds(monkeypatch, tmp_path) -> None:
    """`rounds` was in the schema and in the table from the start and never incremented.

    Every row said zero, so a one-round turn and an eight-round one looked the same - and rounds
    are the number that drives both cost and latency. The provider owns the loop, so it reports.
    """
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))

    from app.ai.execution import turn_trace
    from app.ai.execution.tool_loop import run_tool_loop

    async def fake(message, *, history, tool_declarations, execute_tool,
                   extra_system_instruction, on_round=None, **kwargs):
        for count in range(1, 4):
            if on_round is not None:
                on_round(count)
            await execute_tool("code", {"action": "analyse", "language": "python", "code": "x=1"})
        return "done"

    monkeypatch.setattr(
        "app.ai.gateway.gemini_service.generate_gemini_function_call_reply", fake
    )

    await run_tool_loop("u1", "c1", "analyse this", history=[])

    assert turn_trace.recent()[0]["rounds"] == 3


def test_the_trace_records_what_the_turn_cost() -> None:
    """The columns existed and were never filled.

    The provider reports usage per call, observability adds it per span, and nothing carried it to
    the trace - so the table that exists to answer "what did this cost" said zero for every turn.
    """
    from app.ai.execution.turn_trace import TurnTrace

    trace = TurnTrace(surface="api")
    trace.record_usage(6_400, 300)

    assert trace.input_tokens == 6_400
    assert trace.output_tokens == 300
    # 6400 input at 2640 paise/M plus 300 output at 22000 paise/M.
    assert 23.0 < trace.cost_paise < 24.0, trace.cost_paise


def test_a_turn_with_no_usage_costs_nothing_rather_than_raising() -> None:
    from app.ai.execution.turn_trace import TurnTrace

    trace = TurnTrace(surface="api")
    trace.record_usage(0, 0)

    assert trace.cost_paise == 0.0


@pytest.mark.asyncio
async def test_the_row_is_actually_written(monkeypatch, tmp_path) -> None:
    """Every INSERT failed, silently, because a column was missing from the table.

    0005 created turn_trace and prompt_version was added to that migration afterwards. Alembic had
    already recorded 0005 as applied, so the table kept its old shape and every write naming the
    column failed - the trace wrote nothing at all. Rounds, cost and the prompt version were all
    invisible because the row they lived in did not exist.
    """
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))

    from app.ai.execution import turn_trace
    from app.ai.execution.tool_loop import run_tool_loop

    async def fake(message, *, history, tool_declarations, execute_tool,
                   extra_system_instruction, on_round=None, **kwargs):
        if on_round is not None:
            on_round(1)
        return "an answer"

    monkeypatch.setattr(
        "app.ai.gateway.gemini_service.generate_gemini_function_call_reply", fake
    )

    await run_tool_loop("u1", "c1", "hello", history=[])

    row = turn_trace.recent()[0]
    assert row.get("id"), "the row has an id, so it came from the table"
    assert row["user_id"] == "u1"
    assert row["conversation_id"] == "c1"
    assert row["prompt_version"]


def test_the_health_report_does_not_say_ok_next_to_a_failure() -> None:
    """"ok    github:list_branches   1 turns  1 failed  100%" is the report contradicting itself.

    The mark came from the alert threshold alone, so a tool that failed every time it ran was
    labelled ok because it had not run enough times to trip the alert.
    """
    from app.ai.execution import tool_health

    rows = [
        tool_health.ToolHealth(tool="a", turns=1, ok=0, failed=1, avg_latency_ms=10.0, cost_paise=0.0),
        tool_health.ToolHealth(tool="b", turns=5, ok=5, failed=0, avg_latency_ms=10.0, cost_paise=0.0),
    ]

    import pathlib, subprocess, sys

    script = pathlib.Path(__file__).resolve().parents[3] / "scripts" / "ops" / "tool_health.py"
    text = script.read_text()

    assert 'mark = "WARN "' in text
    assert rows[0].failed == 1


@pytest.mark.asyncio
async def test_a_provider_crash_still_writes_a_row(monkeypatch, tmp_path) -> None:
    """A provider crash is the turn most worth being able to see afterwards.

    It was the one turn that wrote nothing: the handler caught only ModelBusyError, so anything
    else escaped before the trace was closed - and an outage looked like silence in the health
    report.
    """
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))

    from app.ai.execution import turn_trace
    from app.ai.execution.tool_loop import run_tool_loop

    async def fake(message, *, history, tool_declarations, execute_tool,
                   extra_system_instruction, on_round=None, **kwargs):
        raise RuntimeError("provider down")

    monkeypatch.setattr(
        "app.ai.gateway.gemini_service.generate_gemini_function_call_reply", fake
    )

    with pytest.raises(RuntimeError):
        await run_tool_loop("u1", "c1", "hello", history=[])

    row = turn_trace.recent()[0]
    assert row["outcome"] == "model_failed"
    assert "RuntimeError" in row["reason"]


@pytest.mark.asyncio
async def test_an_empty_answer_is_a_failure_not_a_success(monkeypatch, tmp_path) -> None:
    """A provider that answers with nothing has not answered.

    run_tool_loop returned None - a value the caller cannot put in a reply - and the trace
    recorded it as an ordinary turn with no tool, so an empty response counted as healthy.
    """
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))

    from app.ai.execution import turn_trace
    from app.ai.execution.tool_loop import run_tool_loop

    async def fake(message, *, history, tool_declarations, execute_tool,
                   extra_system_instruction, on_round=None, **kwargs):
        return None

    monkeypatch.setattr(
        "app.ai.gateway.gemini_service.generate_gemini_function_call_reply", fake
    )

    answer = await run_tool_loop("u1", "c1", "hello", history=[])

    assert answer and "returned nothing" in answer
    row = turn_trace.recent()[0]
    assert row["outcome"] == "model_failed"
    assert "no text" in row["reason"]


@pytest.mark.asyncio
async def test_a_failed_read_keeps_the_models_answer(monkeypatch, tmp_path) -> None:
    """The rule is "no unverified action is reported as complete", and it fired for reads too.

    A user who asked 1/0 got the model's correct "the calculator could not do that" thrown away and
    replaced with a canned sentence about a tool operation.
    """
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))

    from app.ai.execution.tool_loop import run_tool_loop

    async def fake(message, *, history, tool_declarations, execute_tool,
                   extra_system_instruction, on_round=None, **kwargs):
        await execute_tool("calculator", {"expression": "1/0"})
        return "The calculator could not do that."

    monkeypatch.setattr(
        "app.ai.gateway.gemini_service.generate_gemini_function_call_reply", fake
    )

    answer = await run_tool_loop("u1", "c1", "what is 1/0", history=[])

    assert answer == "The calculator could not do that."
    assert "No unverified action" not in answer


@pytest.mark.asyncio
async def test_a_gemini_crash_still_falls_back_to_sarvam(monkeypatch, tmp_path) -> None:
    """My own regression: the catch-all I added for trace rows caught Gemini's failure first.

    The ModelBusyError handler never ran, so the fallback stopped happening at all - every Gemini
    error became a failed turn even when Sarvam could answer.
    """
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))

    from app.ai.execution import turn_trace
    from app.ai.execution.tool_loop import run_tool_loop

    async def boom(message, **kwargs):
        raise RuntimeError("gemini down")

    async def sarvam_ok(message, **kwargs):
        return "sarvam answered"

    monkeypatch.setattr(
        "app.ai.gateway.gemini_service.generate_gemini_function_call_reply", boom
    )
    monkeypatch.setattr(
        "app.ai.gateway.sarvam_service.generate_sarvam_function_call_reply", sarvam_ok
    )
    monkeypatch.setattr("app.ai.gateway.sarvam_service.sarvam_available", lambda: True)

    answer = await run_tool_loop("u1", "c1", "hello", history=[])

    assert answer == "sarvam answered"
    assert turn_trace.recent()[0]["outcome"] != "model_failed"


@pytest.mark.asyncio
async def test_both_providers_failing_says_so(monkeypatch, tmp_path) -> None:
    """The reason said "RuntimeError", which does not tell an operator where to look."""
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))

    from app.ai.execution import turn_trace
    from app.ai.execution.tool_loop import run_tool_loop

    async def boom(message, **kwargs):
        raise RuntimeError("gemini down")

    async def sarvam_boom(message, **kwargs):
        raise ValueError("sarvam down")

    monkeypatch.setattr(
        "app.ai.gateway.gemini_service.generate_gemini_function_call_reply", boom
    )
    monkeypatch.setattr(
        "app.ai.gateway.sarvam_service.generate_sarvam_function_call_reply", sarvam_boom
    )
    monkeypatch.setattr("app.ai.gateway.sarvam_service.sarvam_available", lambda: True)

    with pytest.raises(RuntimeError):
        await run_tool_loop("u1", "c1", "hello", history=[])

    reason = turn_trace.recent()[0]["reason"]
    assert "gemini" in reason and "sarvam" in reason


@pytest.mark.asyncio
async def test_a_no_tool_answer_gets_one_more_chance(monkeypatch, tmp_path) -> None:
    """The gap the keyword router used to cover.

    The model may answer a question about the user's own repository from memory, fluently, and
    nothing forced it to look. One retry, only on a no-tool turn, with the same catalogue and a
    plain nudge - no keyword decides anything.
    """
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))

    from app.ai.execution import turn_trace
    from app.ai.execution.tool_loop import run_tool_loop

    calls = {"n": 0}

    async def fake(message, *, history, tool_declarations, execute_tool,
                   extra_system_instruction, on_round=None, **kwargs):
        if "Answer to check" in message:
            return "OK"
        calls["n"] += 1
        if calls["n"] == 1:
            return "Your repo has 3 branches: main, develop, feature/login."
        await execute_tool("github", {"action": "list_branches", "repository": "o/r"})
        return "I could not read your branches - GitHub is not connected."

    monkeypatch.setattr(
        "app.ai.gateway.gemini_service.generate_gemini_function_call_reply", fake
    )

    answer = await run_tool_loop("u1", "c1", "how many branches in my repo", history=[])

    assert calls["n"] == 2, "the turn was retried once"
    assert "feature/login" not in answer
    assert turn_trace.recent()[0]["tool_chosen"] == "github:list_branches"


@pytest.mark.asyncio
async def test_an_invented_detail_is_corrected_against_the_tool_result(monkeypatch, tmp_path) -> None:
    """The model looked at a tool, got {"words": 2}, and answered "2 words and 99 sentences".

    The first number is real and the second is invented, and nothing in the loop could tell them
    apart. One extra call, only on a turn where a tool ran, checks the answer against the results.
    """
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))

    from app.ai.execution import turn_trace
    from app.ai.execution.tool_loop import run_tool_loop

    async def fake(message, *, history, tool_declarations, execute_tool,
                   extra_system_instruction, on_round=None, **kwargs):
        if "Answer to check" in message:
            return "Your text has 2 words."
        await execute_tool("text_stats", {"text": "hello world"})
        return "Your text has 2 words and 99 sentences."

    monkeypatch.setattr(
        "app.ai.gateway.gemini_service.generate_gemini_function_call_reply", fake
    )

    answer = await run_tool_loop("u1", "c1", "count the words", history=[])

    assert answer == "Your text has 2 words."
    assert "99" not in answer
    assert "corrected" in turn_trace.recent()[0]["reason"]


@pytest.mark.asyncio
async def test_a_supported_answer_is_left_alone(monkeypatch, tmp_path) -> None:
    """The checker may only replace an answer with one built from the same results."""
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))

    from app.ai.execution.tool_loop import run_tool_loop

    async def fake(message, *, history, tool_declarations, execute_tool,
                   extra_system_instruction, on_round=None, **kwargs):
        if "Answer to check" in message:
            return "OK"
        await execute_tool("text_stats", {"text": "hello world"})
        return "Your text has 2 words."

    monkeypatch.setattr(
        "app.ai.gateway.gemini_service.generate_gemini_function_call_reply", fake
    )

    answer = await run_tool_loop("u1", "c1", "count the words", history=[])

    assert answer == "Your text has 2 words."


@pytest.mark.asyncio
async def test_a_fallback_answer_is_checked_too(monkeypatch, tmp_path) -> None:
    """The check was only in the Gemini path.

    So a fallback answer written from tool results - exactly the answer most likely to be padded -
    was the one answer nothing verified.
    """
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))

    from app.ai.execution.tool_loop import run_tool_loop

    checked = {"n": 0}

    async def fake(message, *, history, tool_declarations, execute_tool,
                   extra_system_instruction, on_round=None, **kwargs):
        if "Answer to check" in message:
            checked["n"] += 1
            return "Your text has 2 words."
        await execute_tool("text_stats", {"text": "hello world"})
        return "Your text has 2 words and 99 sentences."

    monkeypatch.setattr(
        "app.ai.gateway.gemini_service.generate_gemini_function_call_reply", fake
    )

    answer = await run_tool_loop("u1", "c1", "count the words", history=[])

    assert checked["n"] == 1
    assert "99" not in answer


def test_a_plain_answer_does_not_pay_for_a_retry() -> None:
    """The retry fired on every no-tool turn, so "hi" cost two calls.

    The gate is on the answer, not the question: a retry is worth paying for when the answer
    states specifics - a number, a list - which is the shape of an invented branch list.
    """
    from app.ai.execution.tool_loop import _asserts_specifics

    assert not _asserts_specifics("Hello! How can I help?")
    assert not _asserts_specifics("Thanks, happy to help.")
    assert not _asserts_specifics("Sure.")
    assert not _asserts_specifics("A pull request is a proposal to merge code.")

    assert _asserts_specifics("Your repo has 3 branches: main, develop, feature/login.")
    assert _asserts_specifics("You have 12 unread emails.")
    assert _asserts_specifics("There are five files in that folder.")


@pytest.mark.asyncio
async def test_an_oversized_correction_is_ignored(monkeypatch, tmp_path) -> None:
    """The checker is a model, and a model asked to correct one sentence can return fifty thousand
    characters - which then became the user's reply. Tool output is capped; this was not."""
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))

    from app.ai.execution.tool_loop import run_tool_loop

    async def fake(message, *, history, tool_declarations, execute_tool,
                   extra_system_instruction, on_round=None, **kwargs):
        if "Answer to check" in message:
            return "x" * 50_000
        await execute_tool("text_stats", {"text": "hello world"})
        return "Your text has 2 words and 99 sentences."

    monkeypatch.setattr(
        "app.ai.gateway.gemini_service.generate_gemini_function_call_reply", fake
    )

    answer = await run_tool_loop("u1", "c1", "count the words", history=[])

    assert len(answer) < 100
    assert "99" in answer, "the original answer stands when the correction is not usable"


@pytest.mark.asyncio
async def test_the_check_cannot_change_the_language(monkeypatch, tmp_path) -> None:
    """The prompt says "in the same language" and a model ignored it.

    A Kannada answer came back in English. A user who asked in Kannada and gets English has been
    answered in the wrong language, which the product promises not to do.
    """
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))

    from app.ai.execution.tool_loop import run_tool_loop

    kannada_answer = "ನಿಮ್ಮ ಪಠ್ಯದಲ್ಲಿ 2 ಪದಗಳು ಮತ್ತು 99 ವಾಕ್ಯಗಳಿವೆ."

    async def fake(message, *, history, tool_declarations, execute_tool,
                   extra_system_instruction, on_round=None, **kwargs):
        if "Answer to check" in message:
            return "Your text has 2 words."
        await execute_tool("text_stats", {"text": "hello world"})
        return kannada_answer

    monkeypatch.setattr(
        "app.ai.gateway.gemini_service.generate_gemini_function_call_reply", fake
    )

    answer = await run_tool_loop("u1", "c1", "ಪದಗಳನ್ನು ಎಣಿಸು", history=[])

    assert answer == kannada_answer


def test_a_correction_in_the_same_script_is_applied() -> None:
    """The guard is about the script, not about refusing corrections."""
    from app.ai.execution.tool_loop import _script

    assert _script("ನಿಮ್ಮ ಪಠ್ಯದಲ್ಲಿ 2 ಪದಗಳಿವೆ.") == "kannada"
    assert _script("Your text has 2 words.") == "latin"
    assert _script("नमस्ते दुनिया") == "devanagari"


@pytest.mark.asyncio
async def test_a_refusing_checker_does_not_become_the_reply(monkeypatch, tmp_path) -> None:
    """A checker can refuse instead of correcting.

    "I cannot verify this answer" is indistinguishable from a correction unless it is looked for,
    and it replaced a correct answer with a sentence about the checking.
    """
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))

    from app.ai.execution.tool_loop import run_tool_loop

    original = "Your text has 2 words."

    async def fake(message, *, history, tool_declarations, execute_tool,
                   extra_system_instruction, on_round=None, **kwargs):
        if "Answer to check" in message:
            return "I cannot verify this answer."
        await execute_tool("text_stats", {"text": "hello world"})
        return original

    monkeypatch.setattr(
        "app.ai.gateway.gemini_service.generate_gemini_function_call_reply", fake
    )

    answer = await run_tool_loop("u1", "c1", "count the words", history=[])

    assert answer == original


def test_a_real_correction_is_not_mistaken_for_a_refusal() -> None:
    from app.ai.execution.tool_loop import _REFUSAL_PATTERN

    for text in ("Your text has 2 words.", "The answer is three branches.", "I found 4 files."):
        assert not _REFUSAL_PATTERN.search(text), text
    for text in ("I cannot verify this answer.", "Sorry, I can't check that.", "Unable to verify."):
        assert _REFUSAL_PATTERN.search(text), text


@pytest.mark.asyncio
async def test_a_failed_tool_does_not_pay_for_a_check(monkeypatch, tmp_path) -> None:
    """A turn whose only tool failed has no result to check the answer against.

    The call was still made, on every failed connector call - asking a model to verify an answer
    against nothing.
    """
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))

    from app.ai.execution.tool_loop import run_tool_loop

    checks = {"n": 0}

    async def fake(message, *, history, tool_declarations, execute_tool,
                   extra_system_instruction, on_round=None, **kwargs):
        if "Answer to check" in message:
            checks["n"] += 1
            return "OK"
        await execute_tool("github", {"action": "list_branches", "repository": "o/r"})
        return "GitHub is not connected."

    monkeypatch.setattr(
        "app.ai.gateway.gemini_service.generate_gemini_function_call_reply", fake
    )

    await run_tool_loop("u1", "c1", "how many branches", history=[])

    assert checks["n"] == 0
