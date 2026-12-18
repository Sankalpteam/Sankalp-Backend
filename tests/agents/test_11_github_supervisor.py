"""Agent 11 - the GitHub supervisor.

The model asks; this decides. Everything here is about the boundary: what may be called,
with what arguments, and what is allowed to come back into a prompt.
"""

from __future__ import annotations

import asyncio
import time

import pytest


from app.user.plugins.inbuilt.github import supervisor


def run(call, **kwargs):
    return asyncio.run(supervisor.validate_and_execute(call, **kwargs))


# ---------------------------------------------------------------- 1. declarations


def test_the_declarations_are_function_calling_shaped() -> None:
    declarations = supervisor.get_tool_declarations()

    assert [item["name"] for item in declarations] == [
        "github_list_branches",
        "github_get_diff",
        "github_list_prs",
        "github_get_commit",
    ]

    for item in declarations:
        assert item["description"]
        assert item["parameters"]["type"] == "object"
        assert item["parameters"]["required"]
        for name, schema in item["parameters"]["properties"].items():
            assert schema["type"] in {"string", "integer"}


def test_a_caller_cannot_change_the_declarations() -> None:
    declarations = supervisor.get_tool_declarations()
    declarations[0]["name"] = "something_else"

    assert supervisor.get_tool_declarations()[0]["name"] == "github_list_branches"


# ---------------------------------------------------------------- 2. arguments


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("backend", "backend"),
        ("Sankalp-Backend", "Sankalp-Backend"),
        ("client", "client"),
        ("Sankalpteam/Sankalp-Backend", "Sankalpteam/Sankalp-Backend"),
    ],
)
def test_a_shorthand_is_passed_through_untouched(given: str, expected: str) -> None:
    arguments, problem = supervisor.validate_arguments(
        supervisor.GitHubToolCall("github_list_branches", {"repo": given})
    )

    assert problem is None
    assert arguments["repo"] == expected


@pytest.mark.parametrize(
    "ref",
    ["main; rm -rf /", "main && curl evil", "branch`whoami`", "main..head", "a b", "$(id)"],
)
def test_a_dangerous_ref_never_becomes_a_request(ref: str) -> None:
    arguments, problem = supervisor.validate_arguments(
        supervisor.GitHubToolCall("github_get_diff", {"repo": "backend", "base": ref, "head": "main"})
    )

    assert arguments is None
    assert "invalid git ref" in problem


def test_a_normal_ref_is_accepted() -> None:
    arguments, problem = supervisor.validate_arguments(
        supervisor.GitHubToolCall("github_get_diff", {"repo": "backend", "base": "main", "head": "feat/auth"})
    )

    assert problem is None
    assert arguments["head"] == "feat/auth"


def test_an_unknown_tool_is_refused() -> None:
    arguments, problem = supervisor.validate_arguments(
        supervisor.GitHubToolCall("github_delete_repository", {"repo": "backend"})
    )

    assert arguments is None
    assert "unknown tool" in problem


def test_a_missing_argument_is_refused() -> None:
    arguments, problem = supervisor.validate_arguments(
        supervisor.GitHubToolCall("github_get_diff", {"repo": "backend", "base": "main"})
    )

    assert arguments is None
    assert "missing argument" in problem


def test_a_limit_is_clamped_rather_than_trusted() -> None:
    arguments, _ = supervisor.validate_arguments(
        supervisor.GitHubToolCall("github_list_branches", {"repo": "backend", "limit": "9999"})
    )

    assert arguments["limit"] == 50


# ---------------------------------------------------------------- 3. the scrubber


@pytest.mark.parametrize(
    "secret",
    [
        "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA\n-----END RSA PRIVATE KEY-----",
        "Authorization: Bearer abcdefghijklmnopqrstuvwxyz123456",
        "AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
        "DATABASE_PASSWORD=hunter2hunter2",
        "postgres://admin:s3cr3tp4ss@db.example.com:5432/indoone",
        "ghp_abcdefghijklmnopqrstuvwxyz0123456789",
    ],
)
def test_a_secret_in_a_diff_never_reaches_the_model(secret: str) -> None:
    diff = f"diff --git a/.env b/.env\n+{secret}\n"

    cleaned = supervisor.sanitize_payload(diff)

    assert "hunter2" not in cleaned
    assert "MIIEowIBAAKCAQEA" not in cleaned
    assert "abcdefghijklmnopqrstuvwxyz123456" not in cleaned
    assert "s3cr3tp4ss" not in cleaned
    assert "ghp_" not in cleaned


def test_an_ordinary_diff_is_left_readable() -> None:
    diff = "diff --git a/app/main.py b/app/main.py\n+def handler(request):\n+    return 200\n"

    assert supervisor.sanitize_payload(diff) == diff


def test_a_huge_diff_is_truncated_with_a_notice() -> None:
    diff = "line of a large diff\n" * 2000

    cleaned = supervisor.sanitize_payload(diff)

    assert len(cleaned) < supervisor.MAX_DIFF_CHARS + 200
    assert "[diff truncated" in cleaned
    assert "characters]" in cleaned


# ---------------------------------------------------------------- 4. failures


def test_no_repository_name_resolves_to_ours() -> None:
    from app.user.plugins.inbuilt.github import supervisor

    # The table that used to answer here mapped "backend" and "client" to our own repositories for
    # every account. A bare name is passed through now.
    assert supervisor.resolve_repository("backend") == "backend"
