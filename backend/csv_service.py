import json
import uuid
from pathlib import Path

UPLOAD_DIR = Path(__file__).resolve().parent.parent / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)

CHUNK_SIZE = 1024 * 1024  # 1 MB
MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024  # 2 GB safety cap


def file_dir(file_id: str) -> Path:
    """Folder that holds everything for one upload."""
    # file_id is always a uuid hex we generated, but validate anyway
    if not file_id.isalnum() or len(file_id) != 32:
        raise ValueError("Invalid file_id")
    return UPLOAD_DIR / file_id


def csv_path(file_id: str) -> Path:
    return file_dir(file_id) / "data.csv"


def parquet_path(file_id: str) -> Path:
    return file_dir(file_id) / "data.parquet"


def schema_path(file_id: str) -> Path:
    return file_dir(file_id) / "schema.json"


def new_file_id() -> str:
    return uuid.uuid4().hex


async def save_upload(upload_file) -> str:
    """Stream an UploadFile to disk in chunks. Returns file_id."""
    file_id = new_file_id()
    folder = file_dir(file_id)
    folder.mkdir(parents=True)
    dest = csv_path(file_id)

    written = 0
    try:
        with open(dest, "wb") as out:
            while chunk := await upload_file.read(CHUNK_SIZE):
                written += len(chunk)
                if written > MAX_UPLOAD_BYTES:
                    raise ValueError("File too large")
                out.write(chunk)
    except Exception:
        dest.unlink(missing_ok=True)
        folder.rmdir()
        raise
    return file_id


def load_schema(file_id: str) -> dict:
    with open(schema_path(file_id)) as f:
        return json.load(f)


def file_exists(file_id: str) -> bool:
    try:
        return schema_path(file_id).exists()
    except ValueError:
        return False
