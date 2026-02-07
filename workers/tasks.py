"""Background tasks for ingestion, classification and labeling."""
import os
import time
import redis
from rq import Queue
from pathlib import Path
import sqlite3
import psycopg2
from psycopg2.extras import execute_values
from config.settings import DB_PATH, RAW_DATASET_DIR, PARSED_DIR

# Simple queue helper
redis_url = os.environ.get('REDIS_URL', 'redis://localhost:6379/0')
q = Queue(connection=redis.from_url(redis_url))

# --- New ingestion flow: two-phase, Postgres-first, streaming directory scan, xxhash checksums and OCR pipeline ---
import os as _os
import time as _time
import logging as _logging
try:
    import xxhash as _xxhash
except Exception:
    _xxhash = None

# Operational tuning
MIN_TEXT_LENGTH = int(_os.environ.get('MIN_TEXT_LENGTH', 100))
MAX_OCR_PAGES = int(_os.environ.get('MAX_OCR_PAGES', 300))
MAX_OCR_ATTEMPTS = int(_os.environ.get('MAX_OCR_ATTEMPTS', 3))

# Queues: default for normal processing, 'ocr' queue for OCR-heavy jobs
redis_url = _os.environ.get('REDIS_URL', 'redis://localhost:6379/0')
q = Queue(connection=redis.from_url(redis_url))
q_ocr = Queue('ocr', connection=redis.from_url(redis_url))


def enqueue_scan(path=None, batch_size=1000, exts=None):
    """Phase 1: Scan filesystem once and populate processed_files with status='pending'.

    `exts` is an optional list of lowercase extensions (including the leading '.') to filter
    files. Default retains both text and PDFs for backward compatibility.
    """
    print(f"[DEBUG] enqueue_scan called with path={path}, batch_size={batch_size}, exts={exts}")
    if path is None:
        # Use correct dataset path for deep scan (with space, all VOL*/IMAGES/*/*.pdf)
        path = Path('data/raw/DataSet 10')
    if exts is None:
        exts = ['.txt', '.pdf']
    print(f"[DEBUG] Enqueuing scan_and_populate for path={path}, batch_size={batch_size}, exts={exts}")
    q.enqueue(scan_and_populate, str(path), batch_size, exts)
    return True


def enqueue_scan_pdfs(path=None, batch_size=1000):
    """Convenience: Scan only for PDFs under `data/raw/DataSet 10`."""
    if path is None:
        path = Path('data/raw/DataSet 10')
    q.enqueue(scan_and_populate, str(path), batch_size, ['.pdf'])
    return True


def enqueue_process_pending(batch_size=1000):
    """Phase 2: Enqueue a job for workers to claim and process pending rows."""
    q.enqueue(process_pending_batch, batch_size)
    return True


def enqueue_ocr(batch_size=1000):
    """Enqueue a job for OCR workers to claim pending OCR jobs. Uses dedicated 'ocr' queue."""
    q_ocr.enqueue(process_ocr_batch, batch_size)
    return True


def enqueue_ingest_supervisor(batch_size=500, interval_seconds=10):
    """Enqueue a single supervisor job that will orchestrate ingestion.

    The supervisor will:
    - check how many 'pending' rows exist in processed_files
    - enqueue process_pending_batch(batch_size) if there is work
    - re-enqueue itself with a small delay while work remains

    This avoids local while-loops and lets RQ handle scheduling.
    """
    from datetime import timedelta

    # Schedule the first supervisor run shortly from now
    q.enqueue_in(timedelta(seconds=0), ingest_supervisor, batch_size, interval_seconds)
    return True


def ingest_supervisor(batch_size=500, interval_seconds=10):
    """RQ job that supervises ingestion and keeps workers busy.

    Safe and idempotent:
    - Reads pending-row count from Postgres once
    - If nothing pending, exits quietly
    - If there is work, enqueues a process_pending_batch job
      and re-enqueues itself with a small delay.

    Multiple supervisor jobs can coexist safely because
    process_pending_batch uses SKIP LOCKED and this function
    only enqueues based on a snapshot count.
    """
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        print("[SUPERVISOR] DATABASE_URL not set; cannot supervise ingestion.")
        return

    try:
        conn = psycopg2.connect(database_url)
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM processed_files WHERE status = 'pending'")
        pending = cur.fetchone()[0]
        cur.close()
        conn.close()
    except Exception as e:
        print(f"[SUPERVISOR] Failed to check pending rows: {e}")
        return

    if pending <= 0:
        print("[SUPERVISOR] No pending rows; supervisor exiting.")
        return

    # Enqueue one processing batch; SKIP LOCKED inside process_pending_batch
    # ensures safe concurrent processing if multiple workers run this.
    print(f"[SUPERVISOR] Pending rows: {pending}; enqueuing process_pending_batch({batch_size})")
    q.enqueue(process_pending_batch, batch_size)

    # Re-enqueue supervisor for the next check while work is likely to remain.
    from datetime import timedelta
    q.enqueue_in(timedelta(seconds=interval_seconds), ingest_supervisor, batch_size, interval_seconds)
    print(f"[SUPERVISOR] Re-enqueued self in {interval_seconds} seconds.")

    # --- Recovery and glue logic additions ---
    def recover_stuck_rows(timeout_minutes=60):
        """Mark rows stuck in 'processing' or 'ocr_pending' for too long as 'pending' or 'ocr_failed'."""
        import datetime
        database_url = os.environ.get('DATABASE_URL')
        if not database_url:
            print("Postgres required for stuck-row recovery. Set DATABASE_URL.")
            return
        conn = psycopg2.connect(database_url)
        cur = conn.cursor()
        now = datetime.datetime.utcnow()
        # Recover 'processing' rows
        cur.execute("""
            UPDATE processed_files
            SET status = 'pending', last_error = 'auto-recovered from stuck processing', attempts = attempts + 1
            WHERE status = 'processing' AND (ingested_at IS NULL OR ingested_at < %s)
        """, (now - datetime.timedelta(minutes=timeout_minutes),))
        # Recover 'ocr_pending' rows
        cur.execute("""
            UPDATE processed_files
            SET status = 'ocr_failed', last_error = 'auto-failed from stuck ocr_pending', ocr_attempts = ocr_attempts + 1
            WHERE status = 'ocr_pending' AND (ingested_at IS NULL OR ingested_at < %s)
        """, (now - datetime.timedelta(minutes=timeout_minutes),))
        conn.commit()
        print("Stuck-row recovery complete.")
        cur.close()
        conn.close()



def _ensure_processed_table_pg(cur):
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS processed_files (
            path TEXT PRIMARY KEY,
            filename TEXT,
            size BIGINT,
            mtime BIGINT,
            checksum TEXT,
            status TEXT,
            ingested_at TIMESTAMP WITH TIME ZONE,
            attempts INTEGER DEFAULT 0,
            ocr_attempts INTEGER DEFAULT 0,
            pages_extracted INTEGER DEFAULT 0,
            pages_ocrd INTEGER DEFAULT 0,
            last_error TEXT
        )
        """
    )
    cur.execute("CREATE INDEX IF NOT EXISTS idx_processed_status ON processed_files(status)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_processed_path ON processed_files(path)")


def ensure_schema(conn):
    """Ensure core Postgres tables for documents and chunks exist.

    This is idempotent and safe to call whenever a worker starts processing.
    """
    cur = conn.cursor()
    # Base documents table
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS documents (
            id SERIAL PRIMARY KEY,
            filename TEXT UNIQUE,
            content TEXT,
            pdf_path TEXT,
            ai_label TEXT,
            doc_type TEXT,
            type_source TEXT
        )
        """
    )

    # Chunks table storing text segments and their embeddings
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS chunks (
            id SERIAL PRIMARY KEY,
            doc_id INTEGER REFERENCES documents(id) ON DELETE CASCADE,
            filename TEXT,
            chunk_index INTEGER,
            text TEXT,
            token_count INTEGER,
            checksum TEXT UNIQUE,
            created_at TIMESTAMPTZ,
            embedding DOUBLE PRECISION[]
        )
        """
    )

    conn.commit()
    cur.close()


def _scandir_recursive_roots(root_path):
    """Yield file paths (.txt and .pdf) under root_path, recursing through all VOL*/IMAGES/*/*.pdf (no large lists)."""
    for vol_dir in Path(root_path).glob('VOL*'):
        images_dir = vol_dir / 'IMAGES'
        if images_dir.exists() and images_dir.is_dir():
            for subdir in images_dir.iterdir():
                if subdir.is_dir():
                    for pdf in subdir.glob('*.pdf'):
                        yield str(pdf)


def scan_and_populate(path, batch_size=1000, exts=None):
    """Phase 1: Walk the filesystem once and insert rows into processed_files with status='pending'.

    Parameters
    - path: root directory to walk
    - batch_size: number of rows to insert per commit
    - exts: optional list of allowed lowercase extensions (including the leading '.'); if None, uses ['.txt', '.pdf']
    """
    print(f"[DEBUG] scan_and_populate started for path={path}, batch_size={batch_size}, exts={exts}")
    root = Path(path)
    if not root.exists():
        print(f"[ERROR] Scan path {path} does not exist")
        return

    if exts is None:
        exts = ['.txt', '.pdf']
    print(f"[INFO] Starting scan at {path} for extensions: {exts}")
    exts = [e.lower() for e in exts]

    database_url = os.environ.get('DATABASE_URL')
    print(f"[DEBUG] scan_and_populate: DATABASE_URL={database_url}")
    count = 0
    inserted = 0
    pdf_sample = []  # store first 10 PDF paths discovered for verification

    def _file_ok(p: Path):
        return p.suffix.lower() in exts

    # Use Postgres if available
    if database_url:
        print("[DEBUG] Using Postgres backend for scan_and_populate")
        conn = psycopg2.connect(database_url)
        cur = conn.cursor()
        print("[DEBUG] Creating processed_files table in Postgres (if not exists)...")
        _ensure_processed_table_pg(cur)
        conn.commit()
        print("[DEBUG] processed_files table creation committed.")

        batch = []
        for fp in _scandir_recursive_roots(root):
            p = Path(fp)
            # filter by extension (case-insensitive)
            if not _file_ok(p):
                continue

            # store pdf sample (first 10) for logging
            if p.suffix.lower() == '.pdf' and len(pdf_sample) < 10:
                pdf_sample.append(str(p))

            # Store container-valid, Linux-style paths so workers running
            # inside Docker can access files via the /data mount.
            rel = _normalize_path_for_container(str(p))
            fname = p.name
            try:
                stat = p.stat()
                size = stat.st_size
                mtime = int(stat.st_mtime)
            except Exception:
                size = None
                mtime = None

            batch.append((rel, fname, size, mtime, 'pending', None, 0, None))
            count += 1
            if len(batch) >= batch_size:
                execute_values(cur,
                    "INSERT INTO processed_files (path, filename, size, mtime, status, ingested_at, attempts, last_error) VALUES %s ON CONFLICT (path) DO UPDATE SET filename=EXCLUDED.filename, size=EXCLUDED.size, mtime=EXCLUDED.mtime, status=EXCLUDED.status WHERE processed_files.status IS DISTINCT FROM 'pending'",
                    batch
                )
                conn.commit()
                inserted += len(batch)
                batch = []
                if inserted % 1000 == 0:
                    print(f"Scan inserted {inserted} pending files so far")
        if batch:
            execute_values(cur,
                "INSERT INTO processed_files (path, filename, size, mtime, status, ingested_at, attempts, last_error) VALUES %s ON CONFLICT (path) DO UPDATE SET filename=EXCLUDED.filename, size=EXCLUDED.size, mtime=EXCLUDED.mtime, status=EXCLUDED.status WHERE processed_files.status IS DISTINCT FROM 'pending'",
                batch
            )
            conn.commit()
            inserted += len(batch)

        cur.close()
        conn.close()

    else:
        print("[DEBUG] Using SQLite fallback for scan_and_populate")
        # Fallback: insert into SQLite processed_files (create table if necessary)
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        print("[DEBUG] Creating processed_files table in SQLite (if not exists)...")
        cur.execute('''
            CREATE TABLE IF NOT EXISTS processed_files (
                path TEXT PRIMARY KEY,
                filename TEXT,
                size INTEGER,
                mtime INTEGER,
                checksum TEXT,
                status TEXT,
                ingested_at TIMESTAMP,
                attempts INTEGER DEFAULT 0,
                ocr_attempts INTEGER DEFAULT 0,
                pages_extracted INTEGER DEFAULT 0,
                pages_ocrd INTEGER DEFAULT 0,
                last_error TEXT
            )
        ''')
        cur.execute('CREATE INDEX IF NOT EXISTS idx_processed_status ON processed_files(status)')
        cur.execute('CREATE INDEX IF NOT EXISTS idx_processed_path ON processed_files(path)')
        conn.commit()

        batch = []
        for fp in _scandir_recursive_roots(root):
            p = Path(fp)
            # filter by extension
            if not _file_ok(p):
                continue

            # store pdf sample (first 10) for logging
            if p.suffix.lower() == '.pdf' and len(pdf_sample) < 10:
                pdf_sample.append(str(p))

            try:
                stat = p.stat()
                size = stat.st_size
                mtime = int(stat.st_mtime)
            except Exception:
                size = None
                mtime = None
            # Even for the SQLite fallback, store normalized container-style
            # paths to keep behaviour consistent with the workers.
            norm_path = _normalize_path_for_container(str(p))
            batch.append((norm_path, p.name, size, mtime, 'pending', None, 0, None))
            count += 1
            if len(batch) >= batch_size:
                cur.executemany('INSERT OR IGNORE INTO processed_files (path, filename, size, mtime, status, ingested_at, attempts, last_error) VALUES (?, ?, ?, ?, ?, ?, ?, ?)', batch)
                conn.commit()
                inserted += len(batch)
                batch = []
                if inserted % 1000 == 0:
                    print(f"Scan inserted {inserted} pending files so far")
        if batch:
            cur.executemany('INSERT OR IGNORE INTO processed_files (path, filename, size, mtime, status, ingested_at, attempts, last_error) VALUES (?, ?, ?, ?, ?, ?, ?, ?)', batch)
            conn.commit()
            inserted += len(batch)

        cur.close()
        conn.close()

    # Log sample PDF paths for verification (if any)
    if pdf_sample:
        print("Sample PDFs discovered (first 10):")
        for s in pdf_sample:
            print(' -', s)

    print(f"[INFO] Scan finished; discovered {count} files, inserted {inserted} pending rows")


def _streaming_xxhash(path):
    """Compute a streaming xxhash64 checksum; fallback to sha256 if xxhash not available."""
    if _xxhash:
        h = _xxhash.xxh64()
        with open(path, 'rb') as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    else:
        import hashlib as _hashlib
        h = _hashlib.sha256()
        with open(path, 'rb') as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()


def _normalize_path_for_container(p: str) -> str:
    """Normalize any stored path to a container-valid Linux path under /data.

    Behaviour:
    - Replaces backslashes with forward slashes.
    - Strips Windows drive letters like ``D:/``.
    - Detects embedded ``data/raw/...`` segments and normalizes to ``/data/raw/...``.
    - For already-normalized ``/data/...`` paths, returns them unchanged.

    This helper is used both when *storing* paths in processed_files and when
    resolving them at access time inside containers, so that
    os.path.exists(path) works with the ./data -> /data volume mount.
    """
    if not p:
        return p

    # Normalise backslashes first (Windows -> POSIX)
    norm = p.replace("\\", "/")

    # Strip Windows drive letters, e.g. "D:/..." -> "..."
    if len(norm) >= 2 and norm[1] == ":" and norm[0].isalpha():
        norm = norm[2:]
        if norm.startswith("/"):
            norm = norm[1:]

    lower = norm.lower()

    # If the path contains a data/raw segment anywhere (absolute or relative),
    # trim everything before it so we end up with "data/raw/...".
    marker = "data/raw/"
    idx = lower.find(marker)
    if idx != -1:
        norm = norm[idx:]

    # Already a canonical container path
    if norm.startswith("/data/"):
        return norm

    # Typical relative path like "data/raw/..." -> "/data/raw/..."
    if norm.startswith("data/"):
        return "/" + norm.lstrip("/")

    # Fallback: treat as relative to /data
    norm = norm.lstrip("/")
    return "/data/" + norm


def _try_extract_pdf_text(path, max_pages=MAX_OCR_PAGES):
    """Attempt fast text extraction from PDF using pypdf. Returns (text, pages_extracted, extract_time, total_pages).
    If pypdf isn't available or extraction fails, returns ("", 0, 0.0, None).
    """
    try:
        from pypdf import PdfReader
    except Exception:
        return "", 0, 0.0, None

    start = _time.time()
    try:
        reader = PdfReader(str(path))
        total_pages = len(reader.pages)
        pages_extracted = 0
        parts = []
        for i, page in enumerate(reader.pages):
            if i >= max_pages:
                break
            try:
                t = page.extract_text() or ""
            except Exception:
                t = ""
            if t and t.strip():
                parts.append(t)
                pages_extracted += 1
        extract_time = _time.time() - start
        return "\n\n".join(parts), pages_extracted, extract_time, total_pages
    except Exception:
        return "", 0, 0.0, None


def process_pending_batch(batch_size=1000):
    """Phase 2: Claim up to batch_size rows with status='pending' using SELECT ... FOR UPDATE SKIP LOCKED and process them."""
    database_url = os.environ.get('DATABASE_URL')
    if not database_url:
        print("[ERROR] Postgres required for safe SKIP LOCKED processing. Set DATABASE_URL.")
        return

    conn = psycopg2.connect(database_url)
    # Ensure base tables exist so ingestion self-heals after a fresh volume
    ensure_schema(conn)
    processed = 0
    import importlib
    from core import chunking, embedding
    max_files = os.environ.get('MAX_FILES')
    max_files = int(max_files) if max_files is not None else None
    total_processed = 0
    while True:
        cur = conn.cursor()
        conn.autocommit = False
        cur.execute("BEGIN")
        cur.execute("SELECT path FROM processed_files WHERE status = 'pending' FOR UPDATE SKIP LOCKED LIMIT %s", (batch_size,))
        rows = cur.fetchall()
        if not rows:
            conn.commit()
            cur.close()
            break
        paths = [r[0] for r in rows]
        to_insert_docs = []
        to_update_processed = []
        to_insert_chunks = []
        to_insert_embeddings = []
        for p in paths:
            if max_files is not None and total_processed >= max_files:
                break
            try:
                # Normalise any host-style Windows paths to the
                # container's filesystem layout before accessing.
                local_path = Path(_normalize_path_for_container(p))
                if not local_path.exists():
                    to_update_processed.append((None, None, None, 'error', _time.strftime('%Y-%m-%dT%H:%M:%SZ'), 1, 'missing_file', p, 0, 0))
                    continue
                checksum = _streaming_xxhash(local_path)
                stat = local_path.stat()
                size = stat.st_size
                mtime = int(stat.st_mtime)
                cur.execute('SELECT checksum, status FROM processed_files WHERE path = %s', (p,))
                existing = cur.fetchone()
                if existing and existing[0] == checksum and existing[1] == 'done':
                    to_update_processed.append((checksum, size, mtime, 'done', _time.strftime('%Y-%m-%dT%H:%M:%SZ'), 0, None, p, 0, 0))
                    total_processed += 1
                    continue
                ext = local_path.suffix.lower()
                if ext == '.pdf':
                    extracted_text, pages_extracted, extract_time, total_pages = _try_extract_pdf_text(local_path)
                    if extract_time is not None:
                        print(f"Extracted pages={pages_extracted}, total_pages={total_pages}, time={extract_time:.2f}s for {p}")
                    if extracted_text and len(extracted_text) >= MIN_TEXT_LENGTH:
                        text = extracted_text
                        pdf_path_val = str(local_path)
                        pages_ocrd_val = 0
                        to_insert_docs.append((local_path.name, text, pdf_path_val, None))
                        to_update_processed.append((checksum, size, mtime, 'done', _time.strftime('%Y-%m-%dT%H:%M:%SZ'), 0, None, p, pages_extracted, pages_ocrd_val))
                        # --- Chunk and embed ---
                        tokens = chunking.tokenize_text(text)
                        chunks = chunking.chunk_tokens(tokens, chunk_size=700, overlap=100)
                        for idx, chunk in enumerate(chunks):
                            chunk_text = chunking.detokenize(chunk)
                            chunk_checksum = checksum + f":{idx}"
                            to_insert_chunks.append((None, local_path.name, idx, chunk_text, len(chunk), chunk_checksum))
                        total_processed += 1
                    else:
                        to_update_processed.append((checksum, size, mtime, 'ocr_pending', None, 0, None, p, pages_extracted, 0))
                        total_processed += 1
                else:
                    with open(local_path, 'r', encoding='utf-8', errors='ignore') as fh:
                        text = fh.read()
                    pdf_path_val = None
                    to_insert_docs.append((local_path.name, text, pdf_path_val, None))
                    to_update_processed.append((checksum, size, mtime, 'done', _time.strftime('%Y-%m-%dT%H:%M:%SZ'), 0, None, p, 0, 0))
                    # --- Chunk and embed ---
                    tokens = chunking.tokenize_text(text)
                    chunks = chunking.chunk_tokens(tokens, chunk_size=700, overlap=100)
                    for idx, chunk in enumerate(chunks):
                        chunk_text = chunking.detokenize(chunk)
                        chunk_checksum = checksum + f":{idx}"
                        to_insert_chunks.append((None, local_path.name, idx, chunk_text, len(chunk), chunk_checksum))
                    total_processed += 1
                if total_processed % 1000 == 0:
                    print(f"Processed {total_processed} files so far")
            except Exception as e:
                to_update_processed.append((None, None, None, 'error', _time.strftime('%Y-%m-%dT%H:%M:%SZ'), 1, repr(e), p, 0, 0))
                continue
        # Bulk insert docs
        if to_insert_docs:
            execute_values(cur, "INSERT INTO documents (filename, content, pdf_path, ai_label) VALUES %s ON CONFLICT (filename) DO NOTHING", to_insert_docs)
        # Bulk insert chunks and embeddings
        if to_insert_chunks:
            # Insert chunks, get their IDs
            execute_values(cur, "INSERT INTO chunks (doc_id, filename, chunk_index, text, token_count, checksum, created_at) VALUES %s ON CONFLICT (checksum) DO NOTHING", [c + (_time.strftime('%Y-%m-%dT%H:%M:%SZ'),) for c in to_insert_chunks])
            # Fetch chunk IDs and texts for embedding
            cur.execute("SELECT id, text FROM chunks WHERE checksum = ANY(%s)", ([c[5] for c in to_insert_chunks],))
            chunk_rows = cur.fetchall()
            chunk_ids = [r[0] for r in chunk_rows]
            chunk_texts = [r[1] for r in chunk_rows]
            # Compute embeddings (local or OpenAI)
            use_local = os.environ.get('USE_LOCAL_EMBEDDINGS') == '1'
            if use_local:
                embs = embedding.get_local_embeddings(chunk_texts)
            else:
                embs = embedding.get_openai_embeddings(chunk_texts)
            # Store embeddings as float[] in Postgres
            for cid, emb in zip(chunk_ids, embs):
                cur.execute("UPDATE chunks SET embedding = %s WHERE id = %s", (emb, cid))
        # Bulk update processed_files
        for item in to_update_processed:
            if len(item) == 8:
                checksum, size, mtime, status, ingested_at, attempts, last_error, path = item
                pages_extracted_val = 0
                pages_ocrd_val = 0
            else:
                checksum, size, mtime, status, ingested_at, attempts, last_error, path, pages_extracted_val, pages_ocrd_val = item
            cur.execute(
                "INSERT INTO processed_files (path, checksum, size, mtime, status, ingested_at, attempts, last_error, pages_extracted, pages_ocrd) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (path) DO UPDATE SET checksum=EXCLUDED.checksum, size=EXCLUDED.size, mtime=EXCLUDED.mtime, status=EXCLUDED.status, ingested_at=EXCLUDED.ingested_at, attempts=processed_files.attempts + EXCLUDED.attempts, last_error=EXCLUDED.last_error, pages_extracted=EXCLUDED.pages_extracted, pages_ocrd=EXCLUDED.pages_ocrd",
                (path, checksum, size, mtime, status, ingested_at, attempts, last_error, pages_extracted_val, pages_ocrd_val)
            )
        conn.commit()
        cur.close()
        if max_files is not None and total_processed >= max_files:
            break
    conn.close()
    print(f"[INFO] Processing finished; processed {total_processed} files")

# New: OCR processing function
def process_ocr_batch(batch_size=1000):
    """Claim up to batch_size rows with status='ocr_pending' and perform OCR (limited by MAX_OCR_PAGES).
    Uses SELECT ... FOR UPDATE SKIP LOCKED to safely claim rows across multiple OCR workers.
    """
    database_url = os.environ.get('DATABASE_URL')
    if not database_url:
        print("Postgres required for OCR SKIP LOCKED processing. Set DATABASE_URL.")
        return

    conn = psycopg2.connect(database_url)
    # Ensure documents/chunks tables exist before inserting OCR results
    ensure_schema(conn)
    processed = 0
    while True:
        cur = conn.cursor()
        conn.autocommit = False
        cur.execute("BEGIN")
        cur.execute("SELECT path, filename, ocr_attempts FROM processed_files WHERE status = 'ocr_pending' FOR UPDATE SKIP LOCKED LIMIT %s", (batch_size,))
        rows = cur.fetchall()
        if not rows:
            conn.commit()
            cur.close()
            break

        to_insert_docs = []
        to_update_processed = []

        for (p, filename, ocr_attempts) in rows:
            try:
                # Normalize host-style paths (e.g. D:\epstein_library\data\raw\...) to
                # the container's filesystem layout before accessing.
                local_path = Path(_normalize_path_for_container(p))
                if not local_path.exists():
                    to_update_processed.append((None, None, None, 'error', _time.strftime('%Y-%m-%dT%H:%M:%SZ'), 1, 'missing_file', p, 0, 0, 0))
                    continue

                if ocr_attempts is None:
                    ocr_attempts = 0

                if ocr_attempts >= MAX_OCR_ATTEMPTS:
                    to_update_processed.append((None, None, None, 'ocr_failed', None, 0, 'max_attempts', p, 0, 0, ocr_attempts))
                    continue

                # Check page count via pypdf to avoid OCR on huge files
                try:
                    from pypdf import PdfReader
                    reader = PdfReader(str(local_path))
                    total_pages = len(reader.pages)
                except Exception:
                    total_pages = None

                if total_pages is not None and total_pages > MAX_OCR_PAGES:
                    to_update_processed.append((None, None, None, 'ocr_failed', None, 0, 'too_many_pages', p, 0, 0, ocr_attempts))
                    continue

                # Perform OCR (limited by MAX_OCR_PAGES)
                try:
                    from scripts.ocr_ingest import ocr_pdf
                    text, pages_ocrd = ocr_pdf(local_path, max_pages=MAX_OCR_PAGES)
                except Exception as e:
                    # record failure and increment attempts
                    to_update_processed.append((None, None, None, 'ocr_pending', None, 0, repr(e), p, 0, 0, ocr_attempts + 1))
                    continue

                # Successful OCR result
                stat = local_path.stat()
                checksum = _streaming_xxhash(local_path)
                size = stat.st_size
                mtime_val = int(stat.st_mtime)

                to_insert_docs.append((filename, text, str(local_path), None))
                to_update_processed.append((checksum, size, mtime_val, 'done', _time.strftime('%Y-%m-%dT%H:%M:%SZ'), 0, None, p, 0, pages_ocrd, 0))

                processed += 1
                if processed % 1000 == 0:
                    print(f"OCR processed {processed} files so far")

            except Exception as e:
                to_update_processed.append((None, None, None, 'error', _time.strftime('%Y-%m-%dT%H:%M:%SZ'), 1, repr(e), p, 0, 0, 0))
                continue

        # Bulk insert docs
        if to_insert_docs:
            execute_values(cur, "INSERT INTO documents (filename, content, pdf_path, ai_label) VALUES %s ON CONFLICT (filename) DO NOTHING", to_insert_docs)

        # Apply processed updates; support extra fields and ocr_attempts
        for item in to_update_processed:
            # item shapes vary; normalize
            if len(item) == 8:
                checksum, size, mtime, status, ingested_at, attempts, last_error, path = item
                pages_extracted_val = 0
                pages_ocrd_val = 0
                ocr_attempts_val = 0
            elif len(item) == 11:
                checksum, size, mtime, status, ingested_at, attempts, last_error, path, pages_extracted_val, pages_ocrd_val, ocr_attempts_val = item
            else:
                # fallback
                checksum, size, mtime, status, ingested_at, attempts, last_error, path, pages_extracted_val, pages_ocrd_val, ocr_attempts_val = item + (0,)

            cur.execute(
                "INSERT INTO processed_files (path, checksum, size, mtime, status, ingested_at, attempts, last_error, pages_extracted, pages_ocrd, ocr_attempts) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (path) DO UPDATE SET checksum=EXCLUDED.checksum, size=EXCLUDED.size, mtime=EXCLUDED.mtime, status=EXCLUDED.status, ingested_at=EXCLUDED.ingested_at, attempts=processed_files.attempts + EXCLUDED.attempts, last_error=EXCLUDED.last_error, pages_extracted=EXCLUDED.pages_extracted, pages_ocrd=EXCLUDED.pages_ocrd, ocr_attempts=EXCLUDED.ocr_attempts",
                (path, checksum, size, mtime, status, ingested_at, attempts, last_error, pages_extracted_val, pages_ocrd_val, ocr_attempts_val)
            )

        conn.commit()
        cur.close()

    conn.close()
    print(f"OCR Processing finished; processed {processed} files")


# Keep existing label/generation functions unchanged below (generate_labels, build_embeddings)



def enqueue_generate_labels(doc_type=None, force=False):
    q.enqueue(generate_labels, doc_type, force)
    return True


def generate_labels(doc_type=None, force=False, batch_commit=10):
    """Wrapper that calls existing generate_labels logic but supports doc_type filtering and force."""
    from scripts.generate_labels import main as gl_main
    # The generate_labels script now supports args --doc-type and --force; call via subprocess
    import subprocess
    cmd = ['python', 'scripts/generate_labels.py']
    if doc_type:
        cmd += ['--doc-type', doc_type]
    if force:
        cmd += ['--force']
    subprocess.run(cmd)

    return True


def enqueue_build_embeddings(batch_size=64, model='text-embedding-3-small'):
    """Queue a background job to build (or rebuild) the FAISS embeddings index."""
    q.enqueue(build_embeddings, batch_size, model)
    return True


def build_embeddings(batch_size=64, model='text-embedding-3-small'):
    """Build embeddings by invoking the scripts/build_embeddings.py script."""
    import subprocess
    print(f"[INFO] Building FAISS embeddings index with batch_size={batch_size}, model={model}")
    cmd = ['python', 'scripts/build_embeddings.py', '--batch-size', str(batch_size), '--model', model]
    subprocess.run(cmd)
    print("[INFO] Embedding build complete.")
    return True

# Glue: trigger FAISS update after ingestion
def trigger_faiss_update():
    print("[INFO] Triggering FAISS index update after ingestion...")
    build_embeddings()
    print("[INFO] FAISS index update triggered.")
    def trigger_faiss_update():
        print("[INFO] Triggering FAISS index update after ingestion...")
        build_embeddings()
        print("[INFO] FAISS index update triggered.")
