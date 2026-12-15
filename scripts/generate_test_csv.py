import duckdb
import sys

rows = int(sys.argv[1]) if len(sys.argv) > 1 else 10_000_000
out = "uploads/test_sales.csv"

con = duckdb.connect()
con.execute(f"""
COPY (
    SELECT
        i AS order_id,
        DATE '2023-01-01' + CAST(random() * 700 AS INTEGER) AS order_date,
        (['Mumbai','Delhi','Indore','Pune','Bangalore','Chennai'])[1 + CAST(random()*5 AS INTEGER)] AS city,
        'Product_' || CAST(random() * 500 AS INTEGER) AS product,
        1 + CAST(random() * 9 AS INTEGER) AS quantity,
        ROUND(random() * 1000, 2) AS revenue
    FROM range({rows}) t(i)
) TO '{out}' (HEADER, DELIMITER ',');
""")
print(f"Created {out} with {rows:,} rows")
