"""The GitHub answer, and the approval rule that guards the writes.

The formatter's job is to hand over the tool's own data rather than a sentence, and the approval rule's
job is to hold only what cannot be undone. The routing tests that used to live here tested a keyword
parser that no longer decides anything - the model chooses the tool.

"""

import pytest

from app.ai.execution import tool_failure
from app.user.plugins.inbuilt.github import chat_tools


_FORMATTER_SAMPLES = {
    "github_list_repositories": {"repositories": [{"full_name": "o/r", "private": False, "default_branch": "main"}]},
    "github_list_assigned_issues": {"issues": [{"number": 1, "title": "t", "html_url": "u"}]},
    "github_list_pull_requests": {"pull_requests": [{"number": 2, "title": "p"}], "repository": "o/r"},
    "github_list_repository_contents": {"contents": [{"type": "file", "path": "a.py", "size": 3}], "repository": "o/r", "path": "/"},
    "github_read_repository_file": {"content": "x = 1", "repository": "o/r", "path": "a.py"},
    "github_search_repository_code": {"results": [{"path": "a.py"}], "query": "q", "repository": "o/r"},
    "github_list_repository_commits": {"commits": [{"sha": "a" * 40, "message": "m"}], "repository": "o/r"},
    "github_compare_repository_commits": {"repository": "o/r", "base": "main", "head": "dev", "files": [{"filename": "a.py", "status": "modified", "additions": 1, "deletions": 2}]},
    "github_list_branches": {"branches": [{"name": "main", "sha": "b" * 40, "protected": True}], "repository": "o/r"},
    "github_list_pull_request_files": {"files": [{"filename": "a.py", "status": "modified", "additions": 1, "deletions": 2}], "repository": "o/r", "number": 4},
    "github_list_check_runs": {"check_runs": [{"name": "test", "status": "completed", "conclusion": "success"}], "repository": "o/r", "ref": "main", "conclusion": "success"},
    "github_get_commit": {"sha": "c" * 40, "repository": "o/r", "message": "m", "author": "a", "date": "d", "files": [{"filename": "a.py", "status": "modified", "additions": 1, "deletions": 0}]},
    "github_create_branch": {"repository": "o/r", "result": {"branch": "terminal", "sha": "d" * 40, "from": "main"}},
    "github_delete_branch": {"repository": "o/r", "result": {"branch": "terminal", "deleted": True}},
    "github_create_pull_request": {"repository": "o/r", "result": {"number": 9, "html_url": "u", "title": "t", "head": "terminal", "base": "main"}},
    "github_merge_pull_request": {"repository": "o/r", "result": {"number": 9, "merged": True, "sha": "e" * 40, "method": "squash"}},
}


@pytest.mark.parametrize("tool,data", sorted(_FORMATTER_SAMPLES.items()))
def test_every_tool_gets_a_formatted_answer(tool, data):
    """The old formatter ended with "GitHub request completed." and dropped the
    data, which is why a branch list came back empty. Every tool must now return
    text that carries its own data."""
    answer = chat_tools._format_github_result(tool, {"ok": True, "result": data})
    assert answer and answer.strip(), tool
    assert answer != "GitHub request completed.", tool


def test_a_branch_list_carries_the_branch_names():
    answer = chat_tools._format_github_result(
        "github_list_branches",
        {"ok": True, "result": {"repository": "o/r", "branches": [{"name": "terminal", "sha": "f" * 40}]}},
    )
    assert "terminal" in answer


def test_an_unknown_tool_hands_over_the_data_not_a_sentence():
    answer = chat_tools._format_github_result(
        "github_something_new", {"ok": True, "result": {"key": "value"}}
    )
    assert "key" in answer


def test_a_failed_result_reports_its_message_to_the_model_not_the_user():
    """The reason still travels - just not as words the user reads.

    The tool used to return "not connected" as its own sentence, and the chat sent that
    sentence as the assistant's reply. The reason is now recorded for the model, which says
    it in the language the person wrote in.
    """
    tool_failure.clear_tool_failure()
    answer = chat_tools._format_github_result("github_list_branches", {"ok": False, "message": "not connected"})

    assert answer == ""
    assert "not connected" in tool_failure.take_tool_failure()


# --------------------------------------------------------------------------- #
# The approval rule
# --------------------------------------------------------------------------- #

def test_the_write_tools_are_declared_and_offered():
    from app.ai.execution.tool_registry import GITHUB_TOOL_DECLARATIONS, GITHUB_WRITE_TOOL_DECLARATIONS

    read_names = {d["name"] for d in GITHUB_TOOL_DECLARATIONS}
    write_names = {d["name"] for d in GITHUB_WRITE_TOOL_DECLARATIONS}
    assert "github_list_branches" in read_names
    assert {"github_create_branch", "github_delete_branch",
            "github_create_pull_request", "github_merge_pull_request"} <= write_names
    # and a read-only query must never pick a write up by accident
    assert not (read_names & write_names)


def test_only_the_irreversible_writes_need_approval():
    """Creating and updating run when asked; deleting and merging are held.

    A branch can be created again in a second, and a file can be written again. A
    deleted branch takes its commits with it and a merged pull request cannot be
    un-merged, so those two still ask.
    """
    from app.ai.execution.tool_registry import TOOL_SPECS

    held = {spec.name for spec in TOOL_SPECS if spec.requires_approval}
    assert {"github_delete_branch", "github_merge_pull_request"} <= held
    for name in ("github_create_branch", "github_create_pull_request", "github_update_repository_file"):
        assert name not in held, name
