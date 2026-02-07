import os
from pathlib import Path

# Allow overriding base directory in containers via EPSTEIN_BASE_DIR env var
BASE_DIR = Path(os.environ.get('EPSTEIN_BASE_DIR', Path(__file__).resolve().parents[1]))

RAW_DIR = BASE_DIR / "data" / "raw"
# Big dataset directory (if present use this for raw files like PDFs)
RAW_DATASET_DIR = RAW_DIR / "dataset10"
PARSED_DIR = BASE_DIR / "data" / "parsed" / "text"
DB_PATH = BASE_DIR / "data" / "database.db"
EXPORT_DIR = BASE_DIR / "exports"

# Ensure local dirs exist when running on host
try:
    PARSED_DIR.mkdir(parents=True, exist_ok=True)
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
except Exception:
    # In some container environments with read-only mounts, mkdir may fail; ignore
    pass
