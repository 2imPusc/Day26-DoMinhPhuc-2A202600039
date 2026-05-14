"""sales-db MCP server.

A custom Model Context Protocol server built with FastMCP. It exposes a small
SQLite sales database through three tools and one resource:

  Tools
    * search_sales     - read sales rows with optional filters
    * insert_sale      - add a new sales record
    * aggregate_sales  - group revenue / units by a column

  Resource
    * sales://schema   - the DDL of the sales table, for dynamic context

Run it with the default stdio transport:

    python server.py

Or expose it over HTTP/SSE for remote clients (see the bottom of the file):

    python server.py --sse

Design notes:
  * Tool docstrings are intentionally detailed - an LLM picks a tool almost
    entirely from its name + description.
  * Tools never raise; on bad input they return a structured
    {"error": ..., "code": ...} dict so the client can recover.
"""

import os
import sys

from mcp.server.fastmcp import FastMCP

import db

mcp = FastMCP("sales-db")

# --- Bonus: bearer-token auth for the SSE/HTTP transport ----------------------
# stdio (local) needs no auth. When served over HTTP the server reads a token
# from the SALES_DB_TOKEN env var and rejects requests without a matching
# "Authorization: Bearer <token>" header.
AUTH_TOKEN = os.environ.get("SALES_DB_TOKEN")


def _error(message: str, code: str) -> dict:
    """Build a structured error payload returned to the MCP client."""
    return {"error": message, "code": code}


@mcp.tool()
async def search_sales(
    region: str | None = None,
    quarter: str | None = None,
    product: str | None = None,
) -> dict:
    """Search sales records in the company sales database.

    Use this when the user wants to look up, list, or filter existing sales
    data - for example "show North region sales in Q3" or "find all Gadget X
    sales". All filters are optional and case-insensitive; omit them to return
    every row (capped at 50). The `product` filter matches partial names.

    Args:
        region: Sales region to filter by (e.g. "North", "South", "East", "West").
        quarter: Fiscal quarter to filter by (e.g. "Q1", "Q2", "Q3", "Q4").
        product: Product name or partial name to filter by.

    Returns:
        {"count": int, "rows": [ {id, region, quarter, product, revenue,
        units_sold}, ... ]} on success, or {"error", "code"} on failure.
    """
    try:
        rows = db.search_sales(region=region, quarter=quarter, product=product)
        return {"count": len(rows), "rows": rows}
    except Exception as exc:  # noqa: BLE001 - surface as structured error
        return _error(f"Failed to search sales: {exc}", "search_failed")


@mcp.tool()
async def insert_sale(
    region: str,
    quarter: str,
    product: str,
    revenue: float,
    units_sold: int,
) -> dict:
    """Insert a new sales record into the company sales database.

    Use this when the user wants to add or record a new sale - for example
    "add a Q4 West sale of Widget B for $9500, 135 units". All fields are
    required. revenue and units_sold must be zero or positive.

    Args:
        region: Sales region (e.g. "North", "South", "East", "West").
        quarter: Fiscal quarter (e.g. "Q1", "Q2", "Q3", "Q4").
        product: Product name.
        revenue: Revenue for this sale in USD, must be >= 0.
        units_sold: Number of units sold, must be >= 0.

    Returns:
        {"status": "inserted", "id": int} on success, or {"error", "code"}
        on validation failure.
    """
    if not region or not region.strip():
        return _error("region must not be empty", "invalid_region")
    if not quarter or not quarter.strip():
        return _error("quarter must not be empty", "invalid_quarter")
    if not product or not product.strip():
        return _error("product must not be empty", "invalid_product")
    if revenue < 0:
        return _error("revenue must be >= 0", "invalid_revenue")
    if units_sold < 0:
        return _error("units_sold must be >= 0", "invalid_units_sold")

    try:
        new_id = db.insert_sale(
            region=region.strip(),
            quarter=quarter.strip(),
            product=product.strip(),
            revenue=revenue,
            units_sold=units_sold,
        )
        return {"status": "inserted", "id": new_id}
    except Exception as exc:  # noqa: BLE001 - surface as structured error
        return _error(f"Failed to insert sale: {exc}", "insert_failed")


@mcp.tool()
async def aggregate_sales(group_by: str, metric: str) -> dict:
    """Aggregate sales data grouped by a column.

    Use this when the user wants a summary, total, average, or breakdown -
    for example "total revenue per region", "average revenue by quarter", or
    "how many sales per product". For raw rows use search_sales instead.

    Args:
        group_by: Column to group by. One of "region", "quarter", "product".
        metric: Aggregation to apply. One of "sum" (total revenue),
            "avg" (average revenue), "count" (number of records).

    Returns:
        {"group_by", "metric", "results": [ {group_key, value, total_units},
        ... ]} on success, or {"error", "code"} on validation failure.
    """
    group_by = (group_by or "").strip().lower()
    metric = (metric or "").strip().lower()

    if group_by not in db.VALID_GROUP_BY:
        return _error(
            f"group_by must be one of {db.VALID_GROUP_BY}, got '{group_by}'",
            "invalid_group_by",
        )
    if metric not in db.VALID_METRICS:
        return _error(
            f"metric must be one of {db.VALID_METRICS}, got '{metric}'",
            "invalid_metric",
        )

    try:
        results = db.aggregate_sales(group_by=group_by, metric=metric)
        return {"group_by": group_by, "metric": metric, "results": results}
    except Exception as exc:  # noqa: BLE001 - surface as structured error
        return _error(f"Failed to aggregate sales: {exc}", "aggregate_failed")


@mcp.resource("sales://schema")
def get_schema() -> str:
    """Expose the sales table DDL so clients can build correct tool calls."""
    return db.get_schema_ddl()


class BearerAuthMiddleware:
    """Pure-ASGI middleware requiring 'Authorization: Bearer <token>'.

    Implemented at the ASGI level (not Starlette's BaseHTTPMiddleware) because
    BaseHTTPMiddleware buffers the response body, which breaks the long-lived
    SSE event stream.
    """

    def __init__(self, app, token: str) -> None:
        self.app = app
        self.token = token

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers") or [])
        auth = headers.get(b"authorization", b"").decode()
        if auth != f"Bearer {self.token}":
            from starlette.responses import JSONResponse

            response = JSONResponse(
                {"error": "unauthorized", "code": "missing_or_bad_token"},
                status_code=401,
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


def _run_sse(host: str = "127.0.0.1", port: int = 8000) -> None:
    """Run the server over SSE/HTTP with optional bearer-token auth.

    stdio transport needs no auth. Over HTTP we wrap FastMCP's Starlette app
    with BearerAuthMiddleware, which requires "Authorization: Bearer
    <SALES_DB_TOKEN>". If SALES_DB_TOKEN is unset the endpoint runs
    unauthenticated (dev only).
    """
    import uvicorn

    app = mcp.sse_app()

    if AUTH_TOKEN:
        app.add_middleware(BearerAuthMiddleware, token=AUTH_TOKEN)
        print(f"SSE server on http://{host}:{port} (bearer-token auth ON)", file=sys.stderr)
    else:
        print(
            f"SSE server on http://{host}:{port} (WARNING: no auth - set "
            "SALES_DB_TOKEN before exposing this server)",
            file=sys.stderr,
        )

    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    # Ensure the database/table exists even if seed_data.py was not run.
    db.init_db()

    if "--sse" in sys.argv:
        _run_sse()
    else:
        mcp.run()
