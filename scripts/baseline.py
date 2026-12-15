import duckdb, time

t = time.time()
r = duckdb.sql("SELECT COUNT(*), SUM(revenue) FROM 'uploads/test_sales.csv'").fetchall()
print(r)
print(f"Took {time.time() - t:.2f}s")
