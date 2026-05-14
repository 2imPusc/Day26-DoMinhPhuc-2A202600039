"""Pytest suite for the sqlite-lab MCP server.

Covers two layers:
  * SQLiteAdapter - direct unit tests of search / insert / aggregate and the
    validation rules (unknown table/column, bad operator/metric, empty insert).
  * MCP tool path - calls the tools through a FastMCP in-memory Client and
    confirms that ValidationError surfaces as a structured {error, code} dict
    instead of raising.

Each test gets a fresh temporary database via the `adapter` fixture, so tests
are isolated and order-independent.
"""

import os
import sys

import pytest

# Make implementation/ importable when pytest is run from the repo root.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from db import SQLiteAdapter, ValidationError  # noqa: E402
from init_db import create_database  # noqa: E402


@pytest.fixture
def adapter(tmp_path):
    db_path = str(tmp_path / "test.db")
    create_database(db_path)
    return SQLiteAdapter(db_path)


# --- schema inspection -------------------------------------------------------
def test_list_tables(adapter):
    assert set(adapter.list_tables()) == {"students", "courses", "enrollments"}


def test_get_table_schema(adapter):
    cols = {c["name"] for c in adapter.get_table_schema("students")}
    assert cols == {"id", "name", "cohort", "score"}


# --- search ------------------------------------------------------------------
def test_search_with_filter(adapter):
    result = adapter.search(
        "students", filters=[{"column": "cohort", "op": "=", "value": "A1"}]
    )
    assert result["count"] == 2
    assert all(row["cohort"] == "A1" for row in result["rows"])


def test_search_ordering_and_pagination(adapter):
    result = adapter.search("students", order_by="score", descending=True, limit=2, offset=1)
    assert len(result["rows"]) == 2
    assert result["offset"] == 1
    assert result["rows"][0]["score"] >= result["rows"][1]["score"]


def test_search_projection(adapter):
    result = adapter.search("students", columns=["name", "score"], limit=1)
    assert set(result["rows"][0].keys()) == {"name", "score"}


def test_search_like_operator(adapter):
    result = adapter.search(
        "students", filters=[{"column": "name", "op": "like", "value": "%a%"}]
    )
    assert result["count"] > 0


# --- insert ------------------------------------------------------------------
def test_insert_returns_payload(adapter):
    result = adapter.insert("courses", {"title": "Compilers", "credits": 4})
    assert result["inserted"]["title"] == "Compilers"
    assert result["inserted"]["credits"] == 4
    assert "id" in result["inserted"]


def test_insert_empty_rejected(adapter):
    with pytest.raises(ValidationError) as exc:
        adapter.insert("students", {})
    assert exc.value.code == "empty_insert"


# --- aggregate ---------------------------------------------------------------
@pytest.mark.parametrize("metric", ["count", "avg", "sum", "min", "max"])
def test_aggregate_metrics(adapter, metric):
    column = None if metric == "count" else "score"
    result = adapter.aggregate("students", metric, column=column)
    assert "results" in result
    assert result["results"][0]["value"] is not None


def test_aggregate_group_by(adapter):
    result = adapter.aggregate("students", "avg", column="score", group_by="cohort")
    keys = {row["group_key"] for row in result["results"]}
    assert keys == {"A1", "A2", "B1"}


def test_aggregate_bad_metric_rejected(adapter):
    with pytest.raises(ValidationError) as exc:
        adapter.aggregate("students", "median", column="score")
    assert exc.value.code == "unsupported_metric"


def test_aggregate_missing_column_rejected(adapter):
    with pytest.raises(ValidationError) as exc:
        adapter.aggregate("students", "avg")
    assert exc.value.code == "missing_column"


# --- validation --------------------------------------------------------------
def test_unknown_table_rejected(adapter):
    with pytest.raises(ValidationError) as exc:
        adapter.search("does_not_exist")
    assert exc.value.code == "unknown_table"


def test_unknown_column_rejected(adapter):
    with pytest.raises(ValidationError) as exc:
        adapter.search("students", columns=["bogus"])
    assert exc.value.code == "unknown_column"


def test_unsupported_operator_rejected(adapter):
    with pytest.raises(ValidationError) as exc:
        adapter.search("students", filters=[{"column": "name", "op": "~~", "value": "x"}])
    assert exc.value.code == "unsupported_operator"


# --- MCP tool path -----------------------------------------------------------
@pytest.mark.asyncio
async def test_tool_returns_structured_error(monkeypatch, tmp_path):
    """Through the MCP layer, a bad request must come back as {error, code}."""
    db_path = str(tmp_path / "tool.db")
    create_database(db_path)

    import mcp_server

    monkeypatch.setattr(mcp_server, "adapter", SQLiteAdapter(db_path))

    from fastmcp import Client

    async with Client(mcp_server.mcp) as client:
        ok = (await client.call_tool("search", {"table": "students"})).data
        assert ok["count"] > 0

        bad = (await client.call_tool("search", {"table": "ghost"})).data
        assert bad["code"] == "unknown_table"
        assert "error" in bad
