"""
Rebuild FAISS index from embeddings stored in Postgres, streaming in batches.
"""
import os
import psycopg2
import numpy as np
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).resolve().parents[1]))
from core.embedding import build_faiss_index, save_faiss_index

BATCH_SIZE = int(os.environ.get('FAISS_REBUILD_BATCH', 2048))
INDEX_PATH = os.environ.get('FAISS_INDEX_PATH', 'vectors.index')
MAP_PATH = os.environ.get('FAISS_MAP_PATH', 'vector_map.json')


def stream_embeddings_from_db(database_url, batch_size=BATCH_SIZE):
    conn = psycopg2.connect(database_url)
    cur = conn.cursor(name='emb_stream')  # server-side cursor
    cur.execute("SELECT id, embedding FROM chunks ORDER BY id")
    while True:
        rows = cur.fetchmany(batch_size)
        if not rows:
            break
        ids = [r[0] for r in rows]
        embs = [r[1] for r in rows]
        yield ids, embs
    cur.close()
    conn.close()


def main():
    database_url = os.environ.get('DATABASE_URL')
    if not database_url:
        print("[ERROR] DATABASE_URL not set")
        return
    print("[INFO] Streaming embeddings from DB...")
    all_ids = []
    all_embs = []
    dim = None
    for ids, embs in stream_embeddings_from_db(database_url):
        if not embs:
            continue
        arr = np.array(embs, dtype='float32')
        if dim is None:
            dim = arr.shape[1]
        all_ids.extend(ids)
        all_embs.append(arr)
    if not all_embs:
        print("[ERROR] No embeddings found in DB.")
        return
    xb = np.vstack(all_embs)
    print(f"[INFO] Building FAISS index for {len(all_ids)} vectors of dim {dim}...")
    index = build_faiss_index(xb, dim)
    # Write to temp file, then atomically rename
    tmp_path = INDEX_PATH + '.tmp'
    save_faiss_index(index, tmp_path, all_ids, MAP_PATH)
    os.replace(tmp_path, INDEX_PATH)
    print(f"[INFO] FAISS index written to {INDEX_PATH} and {MAP_PATH}")

if __name__ == '__main__':
    main()
