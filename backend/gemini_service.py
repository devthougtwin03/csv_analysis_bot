import json
import os
import time

from dotenv import load_dotenv
from google import genai
from google.genai import errors, types

load_dotenv()

# Tried in order. Override in .env: GEMINI_MODELS=model-a,model-b
MODELS = [
    m.strip()
    for m in os.getenv("GEMINI_MODELS", "gemini-3.5-flash-lite").split(",")
    if m.strip()
]
RETRIES_PER_MODEL = 3
_client = None


def _get_client():
    global _client
    if _client is None:
        key = os.getenv("GEMINI_API_KEY")
        if not key or key == "your_key_here":
            raise RuntimeError("GEMINI_API_KEY is not set in .env")
        _client = genai.Client(
            api_key=key,
            http_options=types.HttpOptions(timeout=30000),  # 30s, in ms
        )
    return _client


def _generate(contents: str, config) -> str:
    """Call Gemini with retry on overload and fallback to the next model."""
    last_error = None
    for model in MODELS:
        for attempt in range(RETRIES_PER_MODEL):
            try:
                resp = _get_client().models.generate_content(
                    model=model, contents=contents, config=config
                )
                return resp.text or ""
            except errors.ServerError as e:        # 5xx: overloaded/unavailable
                last_error = e
                time.sleep(2 ** attempt)            # 1s, 2s, 4s
            except errors.ClientError as e:        # 4xx
                last_error = e
                if e.code == 429:                   # rate limited: wait and retry
                    time.sleep(2 ** attempt)
                    continue
                if e.code == 404:                   # model name not available: next model
                    break
                raise                               # bad key / bad request: stop now
        print(f"[gemini] model {model} failed, trying next")
    raise RuntimeError(f"Gemini is unavailable right now. Last error: {last_error}")


def _schema_text(schema: dict) -> str:
    lines = [f"Table name: data  ({schema['row_count']:,} rows)", "Columns:"]
    for c in schema["columns"]:
        line = f'  - "{c["name"]}" ({c["type"]})'
        if c.get("samples"):
            line += f"  e.g. {c['samples']}"
        lines.append(line)
    return "\n".join(lines)


SQL_SYSTEM = """You convert questions about a dataset into a single DuckDB SQL query.

Rules:
- Query ONLY the table named `data`. Use only the columns listed.
- Write exactly ONE read-only SELECT statement (WITH ... SELECT is allowed).
- Never write DROP, DELETE, UPDATE, INSERT, CREATE, ALTER, COPY, ATTACH or PRAGMA.
- Never query information_schema or system tables.
- Use double quotes around column names that contain spaces or capitals.
- Prefer aggregation. Never return raw rows from a huge table: add LIMIT 100 or less
  unless the query is an aggregate that returns few rows.
- For "top N" questions use ORDER BY ... DESC LIMIT N.
- When asked which item is highest or lowest, also return the value as a second column.
- If the question is about the table's structure (column names, number of columns,
  column types, row count), answer it directly from the schema above: set "sql" to null
  and put the plain-language answer in "answer".
- If the question cannot be answered with this table, set "sql" and "answer" to null and
  explain why in "reason", in one plain sentence addressed to the user. Never describe
  your own reasoning.
- If the question is unclear or refers to something earlier ("them", "it") that you cannot
  see, set "sql" and "answer" to null and ask the user in "reason" to rephrase it in full.

Respond with JSON only:
{"sql": "<query or null>", "answer": "<text or null>", "reason": "<short note>"}"""

def generate_sql(question: str, schema: dict) -> dict:
    """Returns {"sql": str | None, "answer": str | None, "reason": str}."""
    prompt = f"{_schema_text(schema)}\n\nQuestion: {question}"
    text = _generate(
        prompt,
        types.GenerateContentConfig(
            system_instruction=SQL_SYSTEM,
            response_mime_type="application/json",
            temperature=0,
        ),
    )
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return {"sql": None, "answer": None, "reason": "Could not understand the model response."}
    sql = data.get("sql")
    if isinstance(sql, str):
        sql = sql.strip().rstrip(";").strip() or None
    return {"sql": sql, "answer": data.get("answer"), "reason": data.get("reason", "")}

EXPLAIN_SYSTEM = """You explain query results to a non-technical user in 1-3 short sentences.
Use only the numbers in the result. Do not invent data. Format large numbers with commas.
If the result is empty, say no matching data was found."""


def explain_answer(question: str, sql: str, result: dict) -> str:
    payload = {
        "columns": result["columns"],
        "rows": result["rows"],
        "truncated": result["truncated"],
    }
    prompt = (
        f"Question: {question}\n"
        f"SQL used: {sql}\n"
        f"Result: {json.dumps(payload, default=str)}"
    )
    return _generate(
        prompt,
        types.GenerateContentConfig(system_instruction=EXPLAIN_SYSTEM, temperature=0.2),
    ).strip()
def repair_sql(question: str, schema: dict, bad_sql: str, error: str) -> dict:
    """Ask Gemini to fix a query that failed. Returns {"sql": str | None, "reason": str}."""
    prompt = (
        f"{_schema_text(schema)}\n\n"
        f"Question: {question}\n\n"
        f"This query failed:\n{bad_sql}\n\n"
        f"Error: {error[:500]}\n\n"
        "Write a corrected query."
    )
    text = _generate(
        prompt,
        types.GenerateContentConfig(
            system_instruction=SQL_SYSTEM,
            response_mime_type="application/json",
            temperature=0,
        ),
    )
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return {"sql": None, "reason": "Could not understand the model response."}
    sql = data.get("sql")
    if isinstance(sql, str):
        sql = sql.strip().rstrip(";").strip() or None
    return {"sql": sql, "reason": data.get("reason", "")}