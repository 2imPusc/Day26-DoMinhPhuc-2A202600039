"""sqlite-lab MCP server.

A FastMCP server exposing a small SQLite school database (students, courses,
enrollments) through three tools and two schema resources.

  Tools
    * search     - safe SELECT with filters, projection, ordering, pagination
    * insert     - parameterized INSERT, returns the inserted row
    * aggregate  - COUNT / AVG / SUM / MIN / MAX, optionally grouped

  Resources
    * schema://database            - full database schema snapshot
    * schema://table/{table_name}  - schema of a single table (resource template)

Run with the default stdio transport:

    python implementation/mcp_server.py

Or over HTTP with bearer-token auth (bonus):

    set SQLITE_LAB_TOKEN=secret123        # Windows
    python implementation/mcp_server.py --http

Design notes:
  * Tool docstrings are detailed on purpose - an LLM picks a tool almost
    entirely from its name + description.
  * Tools never raise. ValidationError and unexpected errors are returned as a
    structured {"error", "code"} payload so the client can recover.
  * Identifiers (table/column names) are validated against the live schema
    before reaching SQL; all values are bound as parameters (see db.py).
"""

import os
import sys

from fastmcp import FastMCP

# Support running both as a script (python implementation/mcp_server.py) and as
# a module - fall back to a path tweak so "import db" works either way.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from db import SQLiteAdapter, ValidationError  # noqa: E402
from init_db import DB_PATH, create_database  # noqa: E402

mcp = FastMCP("sqlite-lab")

# Make sure the database exists even if init_db.py was not run separately.
if not os.path.exists(DB_PATH):
    create_database()

adapter = SQLiteAdapter(DB_PATH)

# Bonus: bearer token for the HTTP transport. stdio (local) needs no auth.
AUTH_TOKEN = os.environ.get("SQLITE_LAB_TOKEN")


def _safe(operation, *args, **kwargs) -> dict:
    """Run an adapter call, converting any failure into a structured error."""
    try:
        return operation(*args, **kwargs)
    except ValidationError as exc:
        return {"error": str(exc), "code": exc.code}
    except Exception as exc:  # noqa: BLE001 - never leak a raw traceback
        return {"error": f"{type(exc).__name__}: {exc}", "code": "internal_error"}


@mcp.tool
def search(
    table: str,
    filters: list[dict] | None = None,
    columns: list[str] | None = None,
    limit: int = 20,
    offset: int = 0,
    order_by: str | None = None,
    descending: bool = False,
) -> dict:
    """Search rows in a table of the school database.

    Use this when the user wants to look up, list, or filter records - for
    example "all students in cohort A1", "courses with more than 3 credits",
    or "the top 5 students by score". Tables are: students, courses,
    enrollments (read schema://database for their columns).

    Args:
        table: Table to query. One of "students", "courses", "enrollments".
        filters: Optional list of filter objects, each
            {"column": str, "op": str, "value": any}. Supported ops:
            "=", "!=", "<", "<=", ">", ">=", "like". Filters are AND-ed.
        columns: Optional list of columns to return; omit for all columns.
        limit: Max rows to return (1-200, default 20).
        offset: Rows to skip for pagination (default 0).
        order_by: Optional column to sort by.
        descending: Sort descending when True (default ascending).

    Returns:
        {"table", "count", "limit", "offset", "rows": [...]} on success,
        or {"error", "code"} if the table/column/operator is invalid.
    """
    return _safe(
        adapter.search,
        table,
        columns=columns,
        filters=filters,
        limit=limit,
        offset=offset,
        order_by=order_by,
        descending=descending,
    )


@mcp.tool
def insert(table: str, values: dict) -> dict:
    """Insert a new row into a table of the school database.

    Use this when the user wants to add or record a new record - for example
    "add a student named Lan in cohort B1 with score 84" or "create a course
    'Compilers' worth 4 credits". Provide only real columns of the target
    table; read schema://table/{table_name} first if unsure.

    Args:
        table: Table to insert into. One of "students", "courses",
            "enrollments".
        values: Non-empty object mapping column name -> value. Every key must
            be a real column of the table.

    Returns:
        {"table", "inserted": {<full row including generated id>}} on success,
        or {"error", "code"} if the table is unknown, a column is invalid, or
        values is empty.
    """
    return _safe(adapter.insert, table, values)


@mcp.tool
def aggregate(
    table: str,
    metric: str,
    column: str | None = None,
    filters: list[dict] | None = None,
    group_by: str | None = None,
) -> dict:
    """Compute an aggregate metric over a table of the school database.

    Use this when the user wants a summary, total, average, count, minimum, or
    maximum - for example "average student score by cohort", "how many
    enrollments are there", or "highest course credits". For raw rows use the
    search tool instead.

    Args:
        table: Table to aggregate. One of "students", "courses",
            "enrollments".
        metric: Aggregation to apply. One of "count", "avg", "sum", "min",
            "max". Every metric except "count" requires `column`.
        column: Column to aggregate. Optional only for "count".
        filters: Optional list of filter objects (same shape as in `search`)
            applied before aggregation.
        group_by: Optional column to group results by.

    Returns:
        {"table", "metric", "column", "group_by", "results": [...]} on success,
        or {"error", "code"} if the metric/table/column is invalid.
    """
    return _safe(
        adapter.aggregate,
        table,
        metric,
        column=column,
        filters=filters,
        group_by=group_by,
    )


@mcp.resource("schema://database")
def database_schema() -> dict:
    """Full schema snapshot of the database: every table and its columns."""
    return {"database": os.path.basename(DB_PATH), "tables": adapter.get_database_schema()}


@mcp.resource("schema://table/{table_name}")
def table_schema(table_name: str) -> dict:
    """Schema of a single table. Resource template - {table_name} is dynamic."""
    try:
        return {"table": table_name, "columns": adapter.get_table_schema(table_name)}
    except ValidationError as exc:
        return {"error": str(exc), "code": exc.code}


def _run_http(host: str = "127.0.0.1", port: int = 8000) -> None:
    """Run over HTTP with optional bearer-token auth (bonus task).

    Implemented as pure-ASGI middleware, not Starlette's BaseHTTPMiddleware,
    because BaseHTTPMiddleware buffers the response body and breaks the
    long-lived MCP event stream.
    """
    import uvicorn
    from starlette.middleware import Middleware

    class BearerAuthMiddleware:
        def __init__(self, app, token: str) -> None:
            self.app = app
            self.token = token

        async def __call__(self, scope, receive, send) -> None:
            if scope["type"] != "http":
                await self.app(scope, receive, send)
                return
            headers = dict(scope.get("headers") or [])
            if headers.get(b"authorization", b"").decode() != f"Bearer {self.token}":
                from starlette.responses import JSONResponse

                response = JSONResponse(
                    {"error": "unauthorized", "code": "missing_or_bad_token"},
                    status_code=401,
                )
                await response(scope, receive, send)
                return
            await self.app(scope, receive, send)

    middleware = None
    if AUTH_TOKEN:
        middleware = [Middleware(BearerAuthMiddleware, token=AUTH_TOKEN)]
        print(f"HTTP server on http://{host}:{port} (bearer-token auth ON)", file=sys.stderr)
    else:
        print(
            f"HTTP server on http://{host}:{port} (WARNING: no auth - set "
            "SQLITE_LAB_TOKEN before exposing this server)",
            file=sys.stderr,
        )

    app = mcp.http_app(middleware=middleware)
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    if "--http" in sys.argv:
        _run_http()
    else:
        mcp.run()
