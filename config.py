from pathlib import Path

# Base project directory
BASE_DIR = Path(__file__).resolve().parent

# Raw PDF corpus (read-only)
RAW_DIR = BASE_DIR / "data" / "raw"
# Default dataset directory inside raw (large corpus, note space/case)
RAW_DATASET_DIR = RAW_DIR / "DataSet 10"

# SQLite metadata database
SQLITE_PATH = BASE_DIR / "db" / "corpus.sqlite"

# FAISS index files
INDEX_DIR = BASE_DIR / "index"
FAISS_INDEX_PATH = INDEX_DIR / "faiss_v1.index"
FAISS_META_PATH = INDEX_DIR / "faiss_v1.meta.json"

# Chunking configuration
CHUNK_SIZE = 700
CHUNK_OVERLAP = 100

# Embedding configuration (local, CPU-only)
EMBEDDING_MODEL_NAME = "all-MiniLM-L6-v2"
EMBEDDING_MODEL_VERSION = "1.0"
EMBEDDING_DIM = 384  # all-MiniLM-L6-v2

# Batch sizes
SCAN_BATCH_SIZE = 1000
EMBED_BATCH_SIZE = 512

# Ensure directories exist for local dev
INDEX_DIR.mkdir(parents=True, exist_ok=True)
(SQLITE_PATH.parent).mkdir(parents=True, exist_ok=True)
