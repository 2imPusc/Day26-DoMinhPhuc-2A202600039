"""SQLite data-access layer for the lab MCP server.

All database access goes through SQLiteAdapter so the MCP server
(mcp_server.py) only deals with the protocol and turning ValidationError
into structured error payloads.

Safety model:
  * Table and column names are validated against the live schema before they
    are ever placed into SQL text (identifiers cannot be parameterized).
  * All user values are bound as SQL parameters, never string-concatenated.
  * Filter operators are checked against a fixed allow-list.

The adapter is intentionally generic (it takes a table name) so the same MCP
surface could later sit on top of a different database backend.
"""

import sqlite3
from contextlib import closing

# Allowed filter operators -> how they appear in SQL.
SUPPORTED_OPERATORS = {
    "=": "=",
    "!=": "!=",
    "<": "<",
    "<=": "<=",
    ">": ">",
    ">=": ">=",
    "like": "LIKE",
}

# Allowed aggregate metrics -> SQL function name.
SUPPORTED_METRICS = {
    "count": "COUNT",
    "avg": "AVG",
    "sum": "SUM",
    "min": "MIN",
    "max": "MAX",
}

MAX_LIMIT = 200


class ValidationError(Exception):
    """Raised when a request cannot be safely executed.

    Carries a short machine-readable `code` alongside the human message so the
    MCP layer can return a structured {"error", "code"} payload.
    """

    def __init__(self, message: str, code: str = "validation_error") -> None:
        super().__init__(message)
        self.code = code


class SQLiteAdapter:
    """Thin, safety-checked wrapper around a SQLite database."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path

    # -- connection ----------------------------------------------------------
    def connect(self) -> sqlite3.Connection:
        """Open a connection with row access by column name."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    # -- schema inspection ---------------------------------------------------
    def list_tables(self) -> list[str]:
        """Return the user tables in the database (excludes sqlite internals)."""
        with closing(self.connect()) as conn:
            rows = conn.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
                "ORDER BY name"
            ).fetchall()
        return [row["name"] for row in rows]

    def get_table_schema(self, table: str) -> list[dict]:
        """Return column definitions for one table via PRAGMA table_info."""
        self._validate_table(table)
        with closing(self.connect()) as conn:
            rows = conn.execute(f'PRAGMA table_info("{table}")').fetchall()
        return [
            {
                "name": row["name"],
                "type": row["type"],
                "not_null": bool(row["notnull"]),
                "primary_key": bool(row["pk"]),
            }
            for row in rows
        ]

    def get_database_schema(self) -> dict:
        """Return a {table: [columns...]} snapshot of the whole database."""
        return {table: self.get_table_schema(table) for table in self.list_tables()}

    # -- validation helpers --------------------------------------------------
    def _validate_table(self, table: str) -> None:
        if not table or table not in self.list_tables():
            raise ValidationError(
                f"Unknown table: {table!r}. Available: {self.list_tables()}",
                code="unknown_table",
            )

    def _column_names(self, table: str) -> set[str]:
        return {col["name"] for col in self.get_table_schema(table)}

    def _validate_columns(self, table: str, columns: list[str]) -> None:
        known = self._column_names(table)
        for column in columns:
            if column not in known:
                raise ValidationError(
                    f"Unknown column {column!r} on table {table!r}. "
                    f"Available: {sorted(known)}",
                    code="unknown_column",
                )

    @staticmethod
    def _validate_operator(operator: str) -> str:
        op = (operator or "").lower()
        if op not in SUPPORTED_OPERATORS:
            raise ValidationError(
                f"Unsupported filter operator {operator!r}. "
                f"Supported: {sorted(SUPPORTED_OPERATORS)}",
                code="unsupported_operator",
            )
        return SUPPORTED_OPERATORS[op]

    def _build_where(self, table: str, filters: list[dict] | None) -> tuple[str, list]:
        """Turn a list of {column, op, value} filters into a safe WHERE clause."""
        if not filters:
            return "", []
        clauses: list[str] = []
        params: list = []
        for f in filters:
            if not isinstance(f, dict) or "column" not in f or "value" not in f:
                raise ValidationError(
                    "Each filter must be an object with 'column', 'op', 'value'.",
                    code="bad_filter",
                )
            column = f["column"]
            self._validate_columns(table, [column])
            sql_op = self._validate_operator(f.get("op", "="))
            clauses.append(f'"{column}" {sql_op} ?')
            params.append(f["value"])
        return " WHERE " + " AND ".join(clauses), params

    # -- operations ----------------------------------------------------------
    def search(
        self,
        table: str,
        columns: list[str] | None = None,
        filters: list[dict] | None = None,
        limit: int = 20,
        offset: int = 0,
        order_by: str | None = None,
        descending: bool = False,
    ) -> dict:
        """Run a safe SELECT with optional projection, filters, ordering, paging."""
        self._validate_table(table)

        if columns:
            self._validate_columns(table, columns)
            select_cols = ", ".join(f'"{c}"' for c in columns)
        else:
            select_cols = "*"

        where_sql, params = self._build_where(table, filters)

        order_sql = ""
        if order_by:
            self._validate_columns(table, [order_by])
            order_sql = f' ORDER BY "{order_by}" {"DESC" if descending else "ASC"}'

        if not isinstance(limit, int) or limit < 1 or limit > MAX_LIMIT:
            raise ValidationError(
                f"limit must be an integer between 1 and {MAX_LIMIT}.",
                code="bad_limit",
            )
        if not isinstance(offset, int) or offset < 0:
            raise ValidationError("offset must be a non-negative integer.", code="bad_offset")

        sql = f'SELECT {select_cols} FROM "{table}"{where_sql}{order_sql} LIMIT ? OFFSET ?'
        params = [*params, limit, offset]

        with closing(self.connect()) as conn:
            rows = [dict(r) for r in conn.execute(sql, params).fetchall()]

        return {
            "table": table,
            "count": len(rows),
            "limit": limit,
            "offset": offset,
            "rows": rows,
        }

    def insert(self, table: str, values: dict) -> dict:
        """Insert one row and return the full inserted payload (including id)."""
        self._validate_table(table)
        if not values or not isinstance(values, dict):
            raise ValidationError(
                "values must be a non-empty object of column -> value.",
                code="empty_insert",
            )
        self._validate_columns(table, list(values.keys()))

        cols = list(values.keys())
        placeholders = ", ".join("?" for _ in cols)
        col_sql = ", ".join(f'"{c}"' for c in cols)
        sql = f'INSERT INTO "{table}" ({col_sql}) VALUES ({placeholders})'

        with closing(self.connect()) as conn:
            cursor = conn.execute(sql, [values[c] for c in cols])
            conn.commit()
            new_id = cursor.lastrowid
            row = conn.execute(
                f'SELECT * FROM "{table}" WHERE rowid = ?', (new_id,)
            ).fetchone()

        return {"table": table, "inserted": dict(row) if row else {"id": new_id}}

    def aggregate(
        self,
        table: str,
        metric: str,
        column: str | None = None,
        filters: list[dict] | None = None,
        group_by: str | None = None,
    ) -> dict:
        """Run COUNT / AVG / SUM / MIN / MAX, optionally grouped."""
        self._validate_table(table)

        metric_key = (metric or "").lower()
        if metric_key not in SUPPORTED_METRICS:
            raise ValidationError(
                f"Unsupported metric {metric!r}. Supported: {sorted(SUPPORTED_METRICS)}",
                code="unsupported_metric",
            )
        sql_func = SUPPORTED_METRICS[metric_key]

        if metric_key == "count":
            target = column if column else "*"
            if column:
                self._validate_columns(table, [column])
                target = f'"{column}"'
        else:
            if not column:
                raise ValidationError(
                    f"metric {metric_key!r} requires a 'column'.",
                    code="missing_column",
                )
            self._validate_columns(table, [column])
            target = f'"{column}"'

        select_parts = [f"{sql_func}({target}) AS value"]
        group_sql = ""
        if group_by:
            self._validate_columns(table, [group_by])
            select_parts.insert(0, f'"{group_by}" AS group_key')
            group_sql = f' GROUP BY "{group_by}" ORDER BY "{group_by}"'

        where_sql, params = self._build_where(table, filters)
        sql = f'SELECT {", ".join(select_parts)} FROM "{table}"{where_sql}{group_sql}'

        with closing(self.connect()) as conn:
            rows = [dict(r) for r in conn.execute(sql, params).fetchall()]

        return {
            "table": table,
            "metric": metric_key,
            "column": column,
            "group_by": group_by,
            "results": rows,
        }
