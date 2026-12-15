import json
import threading
import time

import duckdb

from backend.csv_service import UPLOAD_DIR, csv_path, parquet_path, schema_path
from backend.sql_validator import validate_sql

MEMORY_LIMIT = "2GB"
THREADS = 4
TEMP_DIR = UPLOAD_DIR / "_duckdb_tmp"
QUERY_TIMEOUT_SECONDS = 30


def _connect() -> duckdb.DuckDBPyConnection:
    """New in-memory connection with resource limits. Cheap to create."""
    TEMP_DIR.mkdir(exist_ok=True)
    con = duckdb.connect(":memory:")
    con.execute(f"SET memory_limit='{MEMORY_LIMIT}'")
    con.execute(f"SET threads={THREADS}")
    con.execute(f"SET temp_directory='{TEMP_DIR}'")
    return con


def _connect_sandboxed(file_id: str) -> duckdb.DuckDBPyConnection:
    """
    Connection that can read ONLY this upload's Parquet file.
    Order matters: create the view and set the allow-list first,
    then turn external access off, then lock the settings.
    """
    pq = parquet_path(file_id)
    con = _connect()
    con.execute(f"CREATE VIEW data AS SELECT * FROM '{pq}'")
    con.execute(f"SET allowed_paths=['{pq}']")
    con.execute(f"SET allowed_directories=['{TEMP_DIR}']")
    con.execute("SET enable_external_access=false")
    con.execute("SET lock_configuration=true")
    return con


def prepare_file(file_id: str) -> dict:
    """
    One-time work after upload:
      1. Convert CSV -> Parquet (streamed, multi-threaded)
      2. Read schema + row count + text samples from the Parquet file
      3. Save schema.json so we never infer again
    """
    src = csv_path(file_id)
    dst = parquet_path(file_id)

    con = _connect()
    try:
        t = time.time()
        con.execute(
            f"COPY (SELECT * FROM read_csv('{src}', header=true, sample_size=100000)) "
            f"TO '{dst}' (FORMAT PARQUET, COMPRESSION ZSTD)"
        )
        convert_seconds = time.time() - t

        cols = con.execute(f"DESCRIBE SELECT * FROM '{dst}'").fetchall()
        columns = [{"name": c[0], "type": c[1]} for c in cols]
        row_count = con.execute(f"SELECT COUNT(*) FROM '{dst}'").fetchone()[0]

        for col in columns:
            if col["type"] == "VARCHAR":
                name = col["name"].replace('"', '""')
                vals = con.execute(
                    f'SELECT DISTINCT "{name}" FROM \'{dst}\' '
                    f'WHERE "{name}" IS NOT NULL LIMIT 5'
                ).fetchall()
                col["samples"] = [v[0] for v in vals]
    finally:
        con.close()

    schema = {
        "file_id": file_id,
        "row_count": row_count,
        "columns": columns,
        "convert_seconds": round(convert_seconds, 2),
    }
    with open(schema_path(file_id), "w") as f:
        json.dump(schema, f)

    src.unlink(missing_ok=True)
    return schema


def run_query(file_id: str, sql: str, max_rows: int = 200) -> dict:
    """
    Validate, then run a query against one file's Parquet data.
    Raises SQLValidationError (rejected), TimeoutError (too slow),
    or duckdb.Error (e.g. missing column).
    """
    clean_sql = validate_sql(sql)

    con = _connect_sandboxed(file_id)
    timer = threading.Timer(QUERY_TIMEOUT_SECONDS, con.interrupt)
    try:
        t = time.time()
        timer.start()
        # The LIMIT is pushed into the query plan, so huge results are never built.
        cur = con.execute(f"SELECT * FROM ({clean_sql}) AS q LIMIT {max_rows + 1}")
        names = [d[0] for d in cur.description]
        rows = cur.fetchall()
        truncated = len(rows) > max_rows
        return {
            "columns": names,
            "rows": [list(r) for r in rows[:max_rows]],
            "truncated": truncated,
            "seconds": round(time.time() - t, 3),
        }
    except duckdb.InterruptException:
        raise TimeoutError(f"Query took longer than {QUERY_TIMEOUT_SECONDS}s and was cancelled.")
    finally:
        timer.cancel()
        con.close()
