"""Channel GitHub router: route to GitHub only when the user has a connected account.

This prevents plugin tool names from appearing in core channel prompts.
"""

from __future__ import annotations

import pytest

from app.channels import github_router


def test_github_router_skips_when_no_account() -> None:
    assert github_router.should_route_to_github("u1") is False


def test_github_router_allows_when_account_connected() -> None:
    assert github_router.should_route_to_github("u2") is True
