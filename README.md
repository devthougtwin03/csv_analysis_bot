# CSV Analyst Bot

Upload a CSV file (tested with **10 million rows**) and ask questions about it in plain English. Gemini turns each question into SQL, DuckDB runs that SQL on the real data, and Gemini explains the result in simple language.

```text
"Which city has the highest sales?"  ->  "Pune has the highest sales with a total revenue of 1,001,534,808.10."
```

Gemini never sees the full dataset. It only sees the column names, types, a few sample values, and the small result of each query. The numbers in every answer come from DuckDB, not from the language model.

---

## Tech stack and why

| Technology | Role | Why it was chosen |
|---|---|---|
| **Python** | Main language | Simple, and has first-class DuckDB and Gemini libraries. |
| **FastAPI** | Backend and upload API | Small, fast, and supports streaming file uploads and async endpoints. |
| **DuckDB** | Analytical query engine | Columnar and multi-threaded. Runs on a single machine with no server, and can spill to disk instead of running out of memory. |
| **Parquet** (written by DuckDB) | Per-upload cache of the data | Typed and columnar, so queries are about 7x faster than re-parsing the raw CSV every time. Not a database and adds no new dependency. |
| **Gemini API** (`google-genai`) | Question to SQL, and result to explanation | Understands natural language. Only schema and small results are sent to it. |
| **python-dotenv** | Loads the API key from `.env` | Keeps the key on the server and out of the code. |
| **Pandas** | Installed, currently unused | Reserved for small results if needed later. |

Deliberately not used in this version: LangGraph, RAG or vector databases, MySQL or PostgreSQL, authentication, and caching layers.

---

## How it works

### 1. Upload (once per file)

1. The browser sends the CSV to `POST /upload`.
2. The file is **streamed to disk in 1 MB chunks**, so a large file is never held in RAM. It is saved under `uploads/<file_id>/`, where `file_id` is a random 128-bit ID.
3. DuckDB **converts the CSV to Parquet once** (`COPY ... TO ... PARQUET`). 10M rows took about 2.4 seconds in testing.
4. The schema is read **once** and saved as `schema.json`. It holds column names and types, the row count, and up to 5 sample values for each text column. Samples let Gemini see real spellings such as `'Mumbai'`.
5. The raw CSV is deleted. Only the Parquet file and the schema remain.

### 2. Asking a question (every time)

```text
Question
   |
   v
Gemini: schema + question -> one SQL query (or a direct answer, or a refusal)
   |
   v
SQL validator (layer 1)  -> rejects anything that is not one read-only SELECT
   |
   v
DuckDB sandbox (layer 2) -> runs the query on this file's Parquet only
   |        (if DuckDB reports a SQL error, Gemini gets the error and retries once)
   v
Small result (max 200 rows)
   |
   v
Gemini: question + SQL + result -> plain-English answer
   |
   v
Answer shown in the browser, with the SQL and a result table
```

Typical timing on a 10M-row file: the DuckDB query takes about 0.01 to 0.25 seconds. Most of the wait is the two Gemini calls.

### 3. Large-file handling

- Uploads are streamed to disk and never loaded into memory.
- The CSV is never loaded into Pandas.
- Parquet is created once, so schema inference and CSV parsing do not repeat.
- DuckDB has a `memory_limit` and a temp directory, so big queries spill to disk instead of crashing.
- Every query is wrapped as `SELECT * FROM (<query>) LIMIT 201`. Even `SELECT * FROM data` on 10M rows returns only 200 rows.
- Queries are cancelled after 30 seconds.
- Only the schema and compact results go to Gemini.

### 4. Safety

Two independent layers, so one mistake cannot get through:

1. **SQL validator** (`sql_validator.py`): allows exactly one statement, which must be a `SELECT` (checked with DuckDB's own parser). It blocks comments, multiple statements, write and schema keywords (`DROP`, `DELETE`, `UPDATE`, `INSERT`, `COPY`, `ATTACH`, `PRAGMA`, ...), file-reading functions (`read_csv`, `read_parquet`, `glob`, ...) and `information_schema`.
2. **DuckDB sandbox**: each query runs on its own connection that can read only that upload's Parquet file. External file access is disabled and the configuration is locked, so even a query that slipped past the validator cannot read other files.

Other safeguards:

- The Gemini key stays on the server in `.env`.
- Each query only sees the file matching its `file_id`.
- Invalid questions, missing columns, SQL errors, timeouts and AI outages return a clean message instead of a stack trace.
- The web page uses `textContent`, never `innerHTML`, so a malicious value in a CSV cell cannot inject HTML or scripts.

---

## Project structure

```text
csv_analyst_bot/
├── backend/
│   ├── main.py            # FastAPI routes only: /, /health, /upload, /ask, /files/{id}/schema
│   ├── csv_service.py     # Streams uploads to disk, manages per-file paths and schema.json
│   ├── duckdb_service.py  # CSV -> Parquet, schema extraction, sandboxed run_query()
│   ├── gemini_service.py  # generate_sql(), repair_sql(), explain_answer()
│   ├── sql_validator.py   # validate_sql(): the read-only safety check
│   └── qa_service.py      # ask(): the full question -> answer flow
├── frontend/
│   └── index.html         # Single-page upload and chat UI (no build step)
├── scripts/               # Standalone test and helper scripts
│   ├── generate_test_csv.py
│   ├── check_setup.py
│   ├── compare.py
│   ├── test_gemini.py
│   └── test_validator.py
├── uploads/               # Runtime data (git-ignored)
├── .env                   # GEMINI_API_KEY (git-ignored)
├── requirements.txt
└── README.md
```

**Design rule:** every service is a plain Python module with no FastAPI inside it. FastAPI only calls them. This means each piece can be tested alone from a terminal, and each function (`run_query`, `generate_sql`, `ask`, ...) can later be registered as a tool for an agent (for example LangGraph) without rewriting anything.

---

## Setup (Linux)

Requires Python 3.10 or higher.

```bash
git clone <your-repo-url>
cd csv_analyst_bot

python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

mkdir -p uploads
echo "GEMINI_API_KEY=your_real_key_here" > .env
chmod 600 .env
```

Get a key from [Google AI Studio](https://aistudio.google.com/). The model name is set in `backend/gemini_service.py`. If you get a "model not found" error, change it to a model your key can access.

## Run

```bash
uvicorn backend.main:app --reload --reload-dir backend
```

Open <http://127.0.0.1:8000>, upload a CSV, and start asking questions.

`--reload-dir backend` matters. Without it, uvicorn restarts whenever a file appears in `uploads/`, which can kill an upload in progress.

## API

| Method | Path | Description |
|---|---|---|
| GET | `/` | Web UI |
| GET | `/health` | Returns `{"status": "ok"}` |
| POST | `/upload` | Multipart field `file` (a `.csv`). Returns `file_id`, `row_count` and `columns`. |
| GET | `/files/{file_id}/schema` | Returns the stored schema |
| POST | `/ask` | JSON `{"file_id": "...", "question": "..."}`. Returns `ok`, `answer`, `sql`, `columns`, `rows`, `truncated`. |

Example:

```bash
curl -s -X POST http://127.0.0.1:8000/ask \
  -H "Content-Type: application/json" \
  -d '{"file_id": "YOUR_FILE_ID", "question": "Top 5 cities by revenue"}' | python3 -m json.tool
```

## Testing each piece on its own

```bash
# Generate a 10M-row test file
python3 scripts/generate_test_csv.py 10000000

# Gemini + DuckDB, without FastAPI
python3 -m scripts.test_gemini <file_id>

# SQL validator and sandbox
python3 -m scripts.test_validator <file_id>

# Parquet query timings
python3 scripts/compare.py <file_id>
```

## Measured results (10M rows, one local Linux machine)

| Step | Time |
|---|---|
| Raw CSV count + sum | 1.23 s |
| Same query on Parquet | 0.16 s |
| CSV to Parquet conversion (one-time) | about 2.4 s |
| Typical aggregate query | 0.01 to 0.25 s |

Performance depends on file size, available RAM, disk speed and query complexity.

## Known limitations

- **No conversation memory.** Each question is answered alone, so follow-ups like "give me the names of them" are not understood.
- **No real user accounts.** Access to a file is controlled only by its unguessable `file_id`.
- **Uploads are never cleaned up.** Old folders under `uploads/` stay until deleted by hand.
- **Only tested on a clean generated CSV.** Messy real-world files (spaces in column names, missing values, odd date formats) still need testing.
- **Gemini can be overloaded** (503 errors). Retry and fallback logic is a recommended addition.
- **No charts yet.** Results are text and tables only.

## Roadmap

- Test with messy real-world CSVs
- Conversation memory for follow-up questions
- Retry and fallback across Gemini models
- Automatic cleanup of old uploads
- A LangGraph agent that picks tools per question (SQL, charts, and so on), reusing the existing service functions
