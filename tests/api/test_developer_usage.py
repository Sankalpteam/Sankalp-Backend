"""Usage is the trace rows, aggregated - not a second set of numbers that could disagree."""

from __future__ import annotations

import base64
import hashlib
import hmac
import sqlite3
import subprocess
import sys
import time

import pytest
from fastapi.testclient import TestClient

SECRET = "x" * 32


def _token(user: str) -> str:
    def part(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    payload = f"{part(user.encode())}.{part(str(int(time.time())).encode())}"
    signature = hmac.new(SECRET.encode(), payload.encode(), hashlib.sha256).digest()
    return f"{payload}.{part(signature)}"


def _turn(database: str, key: str, user: str, *, tool: str, tokens_in: int, tokens_out: int, cost: int) -> None:
    connection = sqlite3.connect(database)
    connection.execute(
        "INSERT INTO turn_trace (turn_key,user_id,surface,tools_offered,tool_chosen,tool_calls,"
        "outcome,reason,rounds,latency_ms,input_tokens,output_tokens,cost_paise,prompt_version,"
        "created_at) VALUES (?,?,'api',12,?,1,'ok','',2,900,?,?,?,'p1',?)",
        # The real column is a text timestamp. An integer here is what let the crash through: the
        # fixture did not match the database it stood in for.
        (key, user, tool, tokens_in, tokens_out, cost,
         time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())),
    )
    connection.commit()
    connection.close()


@pytest.fixture()
def client(monkeypatch, tmp_path):
    database = str(tmp_path / "usage.sqlite3")
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", database)
    monkeypatch.setenv("INDOONE_AUTH_SECRET", SECRET)
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], capture_output=True, check=True)

    from app.main import app

    return TestClient(app), database


def test_usage_sums_the_turns_of_one_account(client) -> None:
    http, database = client
    _turn(database, "t1", "u1", tool="github:list_branches", tokens_in=1200, tokens_out=300, cost=7)
    _turn(database, "t2", "u1", tool="", tokens_in=800, tokens_out=100, cost=3)
    _turn(database, "t3", "u2", tool="", tokens_in=9999, tokens_out=9999, cost=999)

    body = http.get("/v1/usage", headers={"Authorization": f"Bearer {_token('u1')}"}).json()
    months = body["usage"]
    month = next(iter(months.values()))

    assert month["requests"] == 2, "u2's turn must not be counted"
    assert month["inputTokens"] == 2000
    assert month["outputTokens"] == 400
    assert month["spentPaise"] == 10
    assert month["byAlias"] == {"github": 1}


def test_an_account_with_no_turns_has_no_months(client) -> None:
    http, _ = client

    assert http.get("/v1/usage", headers={"Authorization": f"Bearer {_token('nobody')}"}).json()["usage"] == {}


def test_a_turn_from_years_ago_is_outside_the_window(client) -> None:
    """The query read every row the account had ever written.

    A developer with a hundred thousand turns loaded a hundred thousand rows into memory to produce
    twelve numbers. The screen only asks for recent months.
    """
    http, database = client
    _turn(database, "recent", "u1", tool="", tokens_in=10, tokens_out=5, cost=1)

    connection = sqlite3.connect(database)
    connection.execute(
        "INSERT INTO turn_trace (turn_key,user_id,surface,tools_offered,tool_chosen,tool_calls,"
        "outcome,reason,rounds,latency_ms,input_tokens,output_tokens,cost_paise,prompt_version,"
        "created_at) VALUES ('ancient','u1','api',12,'',0,'ok','',1,1,10,5,1,'p1','2019-01-01 00:00:00')"
    )
    connection.commit()
    connection.close()

    month = next(iter(http.get("/v1/usage", headers={"Authorization": f"Bearer {_token('u1')}"}).json()["usage"].values()))

    assert month["requests"] == 1, "only the recent turn is in the window"


def test_the_log_screen_gets_the_rows_it_reads(client) -> None:
    """The screen was written against a `recent` key this endpoint never returned.

    `(body.recent || [])` is silent about a shape that never arrived, so it rendered an empty table
    with no error at all.
    """
    http, database = client
    _turn(database, "t1", "u1", tool="github:list_branches", tokens_in=1200, tokens_out=300, cost=7)

    body = http.get("/v1/usage", headers={"Authorization": f"Bearer {_token('u1')}"}).json()

    assert len(body["recent"]) == 1
    row = body["recent"][0]
    assert row["alias"] == "github"
    assert row["inputTokens"] == 1200
    assert row["status"] == "ok"
    assert isinstance(row["at"], int) and row["at"] > 0
