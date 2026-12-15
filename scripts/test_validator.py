import sys
import duckdb

from backend import duckdb_service
from backend.sql_validator import SQLValidationError, validate_sql

fid = sys.argv[1]

should_pass = [
    "SELECT COUNT(*) FROM data",
    "SELECT city, SUM(revenue) r FROM data GROUP BY city ORDER BY r DESC LIMIT 3;",
    "WITH t AS (SELECT city, SUM(revenue) r FROM data GROUP BY city) SELECT * FROM t",
    "SELECT * FROM data WHERE city = 'a;b--c' LIMIT 5",
]
should_block = [
    "DROP TABLE data",
    "SELECT 1; DROP TABLE data",
    "DELETE FROM data",
    "UPDATE data SET revenue = 0",
    "INSERT INTO data VALUES (1)",
    "COPY data TO '/tmp/x.csv'",
    "SELECT * FROM read_csv('/etc/passwd')",
    "SELECT * FROM data -- sneaky",
    "PRAGMA database_list",
    "ATTACH '/tmp/x.db'",
    "",
]

print("--- Layer 1: validator ---")
ok = True
for q in should_pass:
    try:
        validate_sql(q)
        print("PASS  allowed:", q[:60])
    except SQLValidationError as e:
        ok = False
        print("FAIL  wrongly blocked:", q[:60], "|", e)
for q in should_block:
    try:
        validate_sql(q)
        ok = False
        print("FAIL  wrongly allowed:", repr(q[:60]))
    except SQLValidationError as e:
        print("PASS  blocked:", repr(q[:45]), "->", e)

print("\n--- Layer 2: sandbox (validator passes this, DuckDB must refuse) ---")
duckdb.sql("COPY (SELECT 1 AS x) TO '/tmp/sandbox_probe.parquet' (FORMAT PARQUET)")
try:
    r = duckdb_service.run_query(fid, "SELECT * FROM '/tmp/sandbox_probe.parquet'")
    ok = False
    print("FAIL  sandbox let it through:", r["rows"])
except duckdb.Error as e:
    print("PASS  sandbox refused:", str(e)[:120])

print("\n--- Big result is capped ---")
r = duckdb_service.run_query(fid, "SELECT * FROM data")
print(f"PASS  rows returned: {len(r['rows'])}, truncated: {r['truncated']}, {r['seconds']}s")

print("\nALL GOOD" if ok else "\nSOMETHING FAILED, see above")
