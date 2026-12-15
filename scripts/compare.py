import sys, time, duckdb

fid = sys.argv[1]
pq = f"uploads/{fid}/data.parquet"

for label, sql in [
    ("count+sum", f"SELECT COUNT(*), SUM(revenue) FROM '{pq}'"),
    ("group by city", f"SELECT city, SUM(revenue) r FROM '{pq}' GROUP BY city ORDER BY r DESC"),
    ("top 10 products", f"SELECT product, SUM(revenue) r FROM '{pq}' GROUP BY product ORDER BY r DESC LIMIT 10"),
]:
    t = time.time()
    duckdb.sql(sql).fetchall()
    print(f"{label:16s} {time.time() - t:.3f}s")
