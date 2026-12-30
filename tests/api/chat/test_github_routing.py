"""API chat routing: GitHub tools should only run when the user has a connected GitHub account.

This prevents leaking plugin tool names into core prompts.
"""

from __future__ import annotations

import pytest

from app.api.chat import github_routing


def test_github_routing_skips_when_no_account() -> None:
    assert github_routing.should_route_to_github("u1") is False


def test_github_routing_allows_when_account_connected() -> None:
    assert github_routing.should_route_to_github("u2") is True
