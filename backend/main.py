from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from pathlib import Path
from fastapi.responses import FileResponse
from backend import csv_service, duckdb_service, qa_service

app = FastAPI(title="CSV Analyst Bot")


class AskRequest(BaseModel):
    file_id: str
    question: str

FRONTEND = Path(__file__).resolve().parent.parent / "frontend" / "index.html"


@app.get("/")
def home():
    return FileResponse(FRONTEND)
@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/upload")
async def upload(file: UploadFile = File(...)):
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(400, "Only .csv files are allowed")

    try:
        file_id = await csv_service.save_upload(file)
    except ValueError as e:
        raise HTTPException(413, str(e))

    try:
        # Runs in a worker thread so other requests are not blocked
        schema = await run_in_threadpool(duckdb_service.prepare_file, file_id)
    except Exception as e:
        raise HTTPException(400, f"Could not read this CSV: {e}")

    return schema


@app.get("/files/{file_id}/schema")
def get_schema(file_id: str):
    if not csv_service.file_exists(file_id):
        raise HTTPException(404, "File not found")
    return csv_service.load_schema(file_id)


@app.post("/ask")
async def ask(req: AskRequest):
    # Plain `def` work (DuckDB + Gemini) runs in a thread so the server stays responsive
    return await run_in_threadpool(qa_service.ask, req.file_id, req.question)
