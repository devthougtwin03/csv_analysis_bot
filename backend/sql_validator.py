import re

import duckdb

MAX_SQL_LENGTH = 5000


class SQLValidationError(ValueError):
    """Raised when a query is rejected before execution."""


_STRING = re.compile(r"'(?:[^']|'')*'")
_QUOTED_IDENT = re.compile(r'"(?:[^"]|"")*"')

_BLOCKED_WORDS = [
    # writes / schema changes
    "drop", "delete", "update", "insert", "create", "alter", "truncate",
    "copy", "export", "import", "attach", "detach", "install", "load",
    "pragma", "vacuum", "checkpoint",
    # file and system access
    "read_csv", "read_csv_auto", "read_parquet", "parquet_scan", "read_json",
    "read_json_auto", "read_text", "read_blob", "glob", "getenv",
    "current_setting", "information_schema",
]
_BLOCKED = re.compile(
    r"\b(" + "|".join(_BLOCKED_WORDS) + r"|duckdb_\w+|pragma_\w+)\b", re.IGNORECASE
)


def validate_sql(sql: str) -> str:
    """Return the cleaned SQL if it is a single read-only SELECT, else raise."""
    if not isinstance(sql, str) or not sql.strip():
        raise SQLValidationError("Empty query.")

    sql = sql.strip().rstrip(";").strip()
    if len(sql) > MAX_SQL_LENGTH:
        raise SQLValidationError("Query is too long.")

    # Look at the query with string literals and quoted names blanked out,
    # so a value like 'a;b--c' is not mistaken for SQL syntax.
    skeleton = _QUOTED_IDENT.sub('""', _STRING.sub("''", sql))

    if "--" in skeleton or "/*" in skeleton:
        raise SQLValidationError("SQL comments are not allowed.")
    if ";" in skeleton:
        raise SQLValidationError("Only one statement is allowed.")

    m = _BLOCKED.search(skeleton)
    if m:
        raise SQLValidationError(f"Not allowed: {m.group(1).upper()}")

    # Let DuckDB's own parser have the final say.
    try:
        statements = duckdb.extract_statements(sql)
    except duckdb.Error as e:
        raise SQLValidationError(f"Invalid SQL syntax: {e}")

    if len(statements) != 1:
        raise SQLValidationError("Only one statement is allowed.")
    if statements[0].type != duckdb.StatementType.SELECT:
        raise SQLValidationError("Only SELECT queries are allowed.")

    return sql
