"""Repeatable end-to-end verification for the sqlite-lab MCP server.

Runs the server in-process through a FastMCP Client and checks the six things
the lab rubric asks for:

  1. the server starts and tools are discoverable
  2. the schema resource (and template) are discoverable
  3. valid tool calls return useful results
  4. invalid tool calls return clear, structured errors
  5. both schema resources are readable
  6. (implied) a client can connect and use the server end-to-end

Usage:

    python implementation/verify_server.py

Exits 0 if every check passes, 1 otherwise. Safe to re-run: it rebuilds the
database first so results are deterministic.
"""

import asyncio
import sys

from fastmcp import Client

import init_db
import mcp_server

_passed = 0
_failed = 0


def check(label: str, condition: bool, detail: str = "") -> None:
    global _passed, _failed
    if condition:
        _passed += 1
        print(f"  PASS  {label}")
    else:
        _failed += 1
        print(f"  FAIL  {label}  {detail}")


async def main() -> int:
    print("Rebuilding database...")
    init_db.create_database()

    async with Client(mcp_server.mcp) as client:
        print("\n[1] Tool discovery")
        tools = {t.name for t in await client.list_tools()}
        check("three tools discoverable", tools == {"search", "insert", "aggregate"}, str(tools))

        print("\n[2] Resource discovery")
        resources = {str(r.uri) for r in await client.list_resources()}
        templates = {t.uriTemplate for t in await client.list_resource_templates()}
        check("schema://database resource", "schema://database" in resources, str(resources))
        check(
            "schema://table/{table_name} template",
            "schema://table/{table_name}" in templates,
            str(templates),
        )

        print("\n[3] Valid tool calls")
        r = (await client.call_tool("search", {"table": "students",
             "filters": [{"column": "cohort", "op": "=", "value": "A1"}]})).data
        check("search returns rows", r.get("count") == 2, str(r))

        r = (await client.call_tool("search", {"table": "students",
             "order_by": "score", "descending": True, "limit": 2})).data
        check("search ordering + pagination", len(r.get("rows", [])) == 2
              and r["rows"][0]["score"] >= r["rows"][1]["score"], str(r))

        r = (await client.call_tool("insert", {"table": "courses",
             "values": {"title": "Compilers", "credits": 4}})).data
        check("insert returns inserted payload",
              r.get("inserted", {}).get("title") == "Compilers"
              and "id" in r.get("inserted", {}), str(r))

        for metric in ("count", "avg", "sum", "min", "max"):
            args = {"table": "students", "metric": metric}
            if metric != "count":
                args["column"] = "score"
            r = (await client.call_tool("aggregate", args)).data
            check(f"aggregate {metric}", "results" in r and not r.get("error"), str(r))

        r = (await client.call_tool("aggregate", {"table": "enrollments",
             "metric": "count", "group_by": "course_id"})).data
        check("aggregate with group_by", len(r.get("results", [])) > 0, str(r))

        print("\n[4] Invalid tool calls return structured errors")
        cases = [
            ("unknown table", {"table": "nope"}, "search", "unknown_table"),
            ("unknown column", {"table": "students", "columns": ["bogus"]}, "search", "unknown_column"),
            ("bad operator", {"table": "students",
             "filters": [{"column": "name", "op": "~~", "value": "x"}]}, "search", "unsupported_operator"),
            ("bad metric", {"table": "students", "metric": "median", "column": "score"},
             "aggregate", "unsupported_metric"),
            ("empty insert", {"table": "students", "values": {}}, "insert", "empty_insert"),
        ]
        for label, args, tool, expected_code in cases:
            r = (await client.call_tool(tool, args)).data
            check(f"{label} -> {expected_code}", r.get("code") == expected_code, str(r))

        print("\n[5] Resources are readable")
        db_schema = (await client.read_resource("schema://database"))[0].text
        check("schema://database readable", "students" in db_schema and "courses" in db_schema)
        tbl_schema = (await client.read_resource("schema://table/enrollments"))[0].text
        check("schema://table/enrollments readable", "student_id" in tbl_schema)

    print(f"\n{'=' * 40}")
    print(f"RESULT: {_passed} passed, {_failed} failed")
    return 0 if _failed == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
