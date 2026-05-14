"""SQLite data layer for the sales-db MCP server.

Keeps all database access in one place so the MCP server (server.py) only
deals with validation and protocol concerns. Uses the sqlite3 stdlib module:
queries are tiny and fast, so synchronous calls are fine even inside async
MCP tool handlers.
"""

import os
import sqlite3

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sales.db")

SCHEMA_DDL = """\
CREATE TABLE IF NOT EXISTS sales (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    region      TEXT    NOT NULL,   -- e.g. North, South, East, West
    quarter     TEXT    NOT NULL,   -- e.g. Q1, Q2, Q3, Q4
    product     TEXT    NOT NULL,   -- product name
    revenue     REAL    NOT NULL,   -- revenue in USD, must be >= 0
    units_sold  INTEGER NOT NULL    -- number of units sold, must be >= 0
);
"""

VALID_GROUP_BY = ("region", "quarter", "product")
VALID_METRICS = ("sum", "avg", "count")


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Create the sales table if it does not exist yet."""
    with _connect() as conn:
        conn.executescript(SCHEMA_DDL)


def get_schema_ddl() -> str:
    """Return the human-readable DDL for the sales table."""
    return SCHEMA_DDL


def search_sales(
    region: str | None = None,
    quarter: str | None = None,
    product: str | None = None,
    limit: int = 50,
) -> list[dict]:
    """Return sales rows matching the optional filters (case-insensitive)."""
    clauses: list[str] = []
    params: list = []
    if region:
        clauses.append("LOWER(region) = LOWER(?)")
        params.append(region)
    if quarter:
        clauses.append("LOWER(quarter) = LOWER(?)")
        params.append(quarter)
    if product:
        clauses.append("LOWER(product) LIKE LOWER(?)")
        params.append(f"%{product}%")

    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"SELECT * FROM sales{where} ORDER BY id LIMIT ?"
    params.append(limit)

    with _connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(row) for row in rows]


def insert_sale(
    region: str,
    quarter: str,
    product: str,
    revenue: float,
    units_sold: int,
) -> int:
    """Insert one sales row and return the new row id."""
    with _connect() as conn:
        cursor = conn.execute(
            "INSERT INTO sales (region, quarter, product, revenue, units_sold) "
            "VALUES (?, ?, ?, ?, ?)",
            (region, quarter, product, revenue, units_sold),
        )
        conn.commit()
        return cursor.lastrowid


def aggregate_sales(group_by: str, metric: str) -> list[dict]:
    """Aggregate revenue/units grouped by a column.

    group_by must be one of VALID_GROUP_BY, metric one of VALID_METRICS.
    Caller is expected to validate before calling.
    """
    if metric == "count":
        agg = "COUNT(*)"
    elif metric == "avg":
        agg = "AVG(revenue)"
    else:  # sum
        agg = "SUM(revenue)"

    sql = (
        f"SELECT {group_by} AS group_key, "
        f"{agg} AS value, "
        f"SUM(units_sold) AS total_units "
        f"FROM sales GROUP BY {group_by} ORDER BY {group_by}"
    )
    with _connect() as conn:
        rows = conn.execute(sql).fetchall()
    return [dict(row) for row in rows]


def count_rows() -> int:
    """Return the total number of rows in the sales table."""
    with _connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0]
