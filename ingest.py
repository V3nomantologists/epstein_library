from __future__ import annotations

import json
import os
from pathlib import Path
from typing import List, Tuple

import numpy as np
from tqdm import tqdm

from config import (
    BASE_DIR,
    RAW_DIR,
    RAW_DATASET_DIR,
    CHUNK_SIZE,
    CHUNK_OVERLAP,
    EMBEDDING_DIM,
)
from utils import pdf as pdf_utils
from utils import chunking as chunk_utils
from utils import embeddings as emb_utils
from utils import faiss_utils
from utils.sqlite_db import init_db, get_conn


def iter_pdf_paths(root: Path, limit: int | None = None) -> List[Path]:
    """Return up to `limit` PDF paths under root (if limit is given).

    This avoids walking the entire tree when you only want a sample,
    which keeps `--limit` runs fast and debuggable.
    """
    paths: List[Path] = []
    for p in root.rglob("*.pdf"):
        if not p.is_file():
            continue
        paths.append(p)
        if limit is not None and len(paths) >= limit:
            break
    return paths


def compute_checksum(path: Path) -> str:
    import xxhash

    h = xxhash.xxh64()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def get_or_create_document(conn, path: Path) -> Tuple[int, str, int, int]:
    """Return (doc_id, checksum, size, mtime), inserting or updating as needed."""
    cur = conn.cursor()
    stat = path.stat()
    size = stat.st_size
    mtime = int(stat.st_mtime)
    checksum = compute_checksum(path)

    cur.execute("SELECT id, checksum, size, mtime FROM documents WHERE path = ?", (str(path),))
    row = cur.fetchone()
    if row:
        doc_id, old_checksum, old_size, old_mtime = row
        if old_checksum == checksum and old_size == size and old_mtime == mtime:
            return doc_id, checksum, size, mtime
        # Document changed; update metadata and allow re-chunking
        cur.execute(
            "UPDATE documents SET checksum = ?, size = ?, mtime = ? WHERE id = ?",
            (checksum, size, mtime, doc_id),
        )
        conn.commit()
        return doc_id, checksum, size, mtime

    cur.execute(
        "INSERT INTO documents (path, checksum, size, mtime, meta) VALUES (?, ?, ?, ?, ?)",
        (str(path), checksum, size, mtime, json.dumps({})),
    )
    doc_id = cur.lastrowid
    conn.commit()
    return doc_id, checksum, size, mtime


def process_batch(paths: List[Path]) -> Tuple[List[int], List[str]]:
    """Process a batch of PDFs into chunks in SQLite and return (chunk_ids, texts)."""
    from config import EMBEDDING_MODEL_NAME, EMBEDDING_MODEL_VERSION

    chunk_ids: List[int] = []
    texts: List[str] = []

    with get_conn() as conn:
        cur = conn.cursor()
        for path in paths:
            doc_id, checksum, size, mtime = get_or_create_document(conn, path)

            # Skip if chunks already exist for this doc with this model
            cur.execute(
                "SELECT COUNT(*) FROM chunks WHERE doc_id = ? AND model_name = ? AND model_version = ?",
                (doc_id, EMBEDDING_MODEL_NAME, EMBEDDING_MODEL_VERSION),
            )
            (cnt_existing,) = cur.fetchone()
            if cnt_existing > 0:
                continue

            text, pages_extracted = pdf_utils.extract_text_from_pdf(path)
            if not text.strip():
                continue

            chunks = chunk_utils.chunk_text(text, chunk_size=CHUNK_SIZE, overlap=CHUNK_OVERLAP)
            for idx, ch_text in enumerate(chunks):
                cur.execute(
                    "INSERT OR IGNORE INTO chunks (doc_id, chunk_index, text, model_name, model_version) VALUES (?, ?, ?, ?, ?)",
                    (doc_id, idx, ch_text, EMBEDDING_MODEL_NAME, EMBEDDING_MODEL_VERSION),
                )
                if cur.lastrowid is not None:
                    chunk_ids.append(cur.lastrowid)
                    texts.append(ch_text)

    return chunk_ids, texts


def embed_all_new_chunks() -> Tuple[np.ndarray, np.ndarray]:
    """Embed any chunks that do not yet have vectors; return (embs, chunk_ids).

    This does not touch FAISS; it only updates SQLite and returns the
    embeddings so the caller can (re)build the index.
    """
    from config import EMBEDDING_MODEL_NAME, EMBEDDING_MODEL_VERSION
    from utils.sqlite_db import get_conn

    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT c.id, c.text
            FROM chunks c
            LEFT JOIN vectors v ON v.chunk_id = c.id
            WHERE v.chunk_id IS NULL
              AND c.model_name = ?
              AND c.model_version = ?
            """,
            (EMBEDDING_MODEL_NAME, EMBEDDING_MODEL_VERSION),
        )
        rows = cur.fetchall()

    if not rows:
        return np.zeros((0, EMBEDDING_DIM), dtype="float32"), np.zeros((0,), dtype="int64")

    chunk_ids = [r[0] for r in rows]
    texts = [r[1] for r in rows]

    embs = emb_utils.encode_texts(texts)
    if embs.shape[0] != len(chunk_ids):
        raise RuntimeError("Embedding count mismatch")

    with get_conn() as conn:
        cur = conn.cursor()
        for cid in chunk_ids:
            cur.execute(
                "INSERT OR REPLACE INTO vectors (chunk_id, dim, faiss_index_pos, embedding_checksum, model_name, model_version) VALUES (?, ?, ?, ?, ?, ?)",
                (cid, EMBEDDING_DIM, -1, None, EMBEDDING_MODEL_NAME, EMBEDDING_MODEL_VERSION),
            )

    return embs, np.array(chunk_ids, dtype="int64")


def rebuild_faiss_index() -> None:
    from utils.sqlite_db import get_conn

    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT chunk_id FROM vectors ORDER BY chunk_id")
        ids_rows = cur.fetchall()
    if not ids_rows:
        raise RuntimeError("No vectors found; run ingestion first.")

    chunk_ids = np.array([r[0] for r in ids_rows], dtype="int64")

    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT id, text FROM chunks WHERE id IN ({})".format(
                ",".join("?" for _ in chunk_ids)
            ),
            tuple(int(i) for i in chunk_ids),
        )
        rows = cur.fetchall()

    id_to_text = {r[0]: r[1] for r in rows}
    texts = [id_to_text[cid] for cid in chunk_ids]

    x = emb_utils.encode_texts(texts)
    index = faiss_utils.build_index(x, chunk_ids)

    # Map FAISS positions directly to chunk_ids by order
    with get_conn() as conn:
        cur = conn.cursor()
        for pos, cid in enumerate(chunk_ids):
            cur.execute(
                "UPDATE vectors SET faiss_index_pos = ? WHERE chunk_id = ?",
                (pos, int(cid)),
            )

    faiss_utils.save_index(index, next_faiss_pos=len(chunk_ids), dim=EMBEDDING_DIM, total=len(chunk_ids))


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Batch ingestion pipeline (PDF -> chunks -> embeddings -> FAISS)")
    parser.add_argument("--root", default=str(RAW_DATASET_DIR), help="Root directory of PDFs (default: data/raw/DataSet 10)")
    parser.add_argument("--limit", type=int, default=None, help="Optional limit on number of PDFs to process")
    args = parser.parse_args()

    root = Path(args.root)
    if not root.exists():
        raise SystemExit(f"Root path {root} does not exist")

    init_db()

    pdf_paths = iter_pdf_paths(root, limit=args.limit)

    print(f"Discovered {len(pdf_paths)} PDFs under {root}")

    BATCH = 1000
    for i in tqdm(range(0, len(pdf_paths), BATCH), desc="Chunking PDFs"):
        batch_paths = pdf_paths[i : i + BATCH]
        process_batch(batch_paths)

    print("Embedding new chunks...")
    embed_all_new_chunks()

    print("Rebuilding FAISS index...")
    rebuild_faiss_index()
    print("Done.")


if __name__ == "__main__":
    main()
