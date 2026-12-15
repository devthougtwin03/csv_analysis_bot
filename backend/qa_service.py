import duckdb

from backend import csv_service, duckdb_service, gemini_service
from backend.sql_validator import SQLValidationError


def ask(file_id: str, question: str) -> dict:
    """
    Full question -> answer flow. Never raises for expected problems;
    returns {"ok": bool, "answer": str, "sql": str | None, ...}.
    """
    question = (question or "").strip()
    if not question:
        return {"ok": False, "answer": "Please type a question.", "sql": None}
    if len(question) > 1000:
        return {"ok": False, "answer": "That question is too long.", "sql": None}
    if not csv_service.file_exists(file_id):
        return {"ok": False, "answer": "File not found. Please upload it again.", "sql": None}

    schema = csv_service.load_schema(file_id)

    try:
        gen = gemini_service.generate_sql(question, schema)
    except RuntimeError as e:
        return {"ok": False, "answer": f"The AI service is unavailable: {e}", "sql": None}

    if not gen["sql"]:
        if gen.get("answer"):  # structure question answered from the schema
            return {"ok": True, "answer": gen["answer"], "sql": None}
        return {"ok": False, "answer": gen["reason"] or "I can't answer that from this data.", "sql": None}

    sql = gen["sql"]
    result = None
    last_error = ""

    # First try, then one repair attempt if DuckDB reports a SQL error.
    for attempt in range(2):
        try:
            result = duckdb_service.run_query(file_id, sql)
            break
        except SQLValidationError as e:
            # Unsafe query: do not retry, do not show the SQL.
            return {"ok": False, "answer": f"That question produced a query I can't run safely ({e}).", "sql": None}
        except TimeoutError as e:
            return {"ok": False, "answer": str(e), "sql": sql}
        except duckdb.Error as e:
            last_error = str(e)
            if attempt == 0:
                try:
                    fix = gemini_service.repair_sql(question, schema, sql, last_error)
                except RuntimeError:
                    break
                if not fix["sql"]:
                    break
                sql = fix["sql"]

    if result is None:
        return {
            "ok": False,
            "answer": "I couldn't run a valid query for that question. Try rephrasing it.",
            "sql": sql,
            "error": last_error[:300],
        }

    try:
        answer = gemini_service.explain_answer(question, sql, result)
    except RuntimeError:
        answer = "Here is the raw result (the AI could not summarise it right now)."

    return {
        "ok": True,
        "answer": answer,
        "sql": sql,
        "columns": result["columns"],
        "rows": result["rows"],
        "truncated": result["truncated"],
        "query_seconds": result["seconds"],
    }
