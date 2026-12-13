"""The eval is a gate, and a gate must not pass when it could not measure.

These are the properties that make the live eval worth having in CI. They run without a
provider key, so they hold on every pull request and on a fork.
"""

from __future__ import annotations

from app.ai.eval.tool_selection_eval import (
    HIT_DIRECT,
    MISS_NO_TOOL,
    CaseResult,
    summarise,
)


def _case(hit: bool, language: str = "en") -> CaseResult:
    """A case that called the right tool, or one that called none."""
    return CaseResult(
        case_id="sel-0001",
        language=language,
        expected="github_list_repositories",
        outcome=HIT_DIRECT if hit else MISS_NO_TOOL,
        called=("github_list_repositories",) if hit else (),
        detail="",
    )


def test_an_empty_run_is_a_failed_run() -> None:
    """A gate that passes because nothing ran looks green and measures nothing."""
    report = summarise([], threshold=0.9)

    assert report.total == 0
    assert report.passed is False


def test_a_score_below_the_threshold_fails() -> None:
    report = summarise([_case(True), _case(False)], threshold=0.9)

    assert report.accuracy == 0.5
    assert report.passed is False


def test_a_score_at_or_above_the_threshold_passes() -> None:
    report = summarise([_case(True)] * 10, threshold=0.9)

    assert report.accuracy == 1.0
    assert report.passed is True


def test_the_misses_are_listed_so_the_failure_can_be_read() -> None:
    """The report's whole value is the list of misses, not the number."""
    report = summarise([_case(True), _case(False)], threshold=0.9)

    assert len(report.failures) == 1
    assert report.failures[0]["expected"] == "github_list_repositories"


def test_accuracy_is_broken_down_by_language() -> None:
    """A change that helps English and breaks Kannada must be visible, not averaged away."""
    report = summarise(
        [_case(True, "en"), _case(True, "en"), _case(False, "kn"), _case(False, "kn")],
        threshold=0.9,
    )

    assert report.by_language["en"]["accuracy"] == 1.0
    assert report.by_language["kn"]["accuracy"] == 0.0
