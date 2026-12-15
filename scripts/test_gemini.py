import sys
from backend import csv_service, duckdb_service, gemini_service

fid = sys.argv[1]
schema = csv_service.load_schema(fid)

questions = [
    "How many rows are there?",
    "What is the total revenue?",
    "Which city has the highest sales?",
    "Show the top 10 products by revenue.",
    "Which month had the highest sales?",
    "What is the average salary?",   # column doesn't exist: should be refused
]

for q in questions:
    print(f"\nQ: {q}")
    g = gemini_service.generate_sql(q, schema)
    print("SQL:", g["sql"])
    if not g["sql"]:
        print("Refused:", g["reason"])
        continue
    result = duckdb_service.run_query(fid, g["sql"])
    print(f"Result ({result['seconds']}s):", result["rows"][:3])
    print("Answer:", gemini_service.explain_answer(q, g["sql"], result))