"""Build and persist FAISS index for documents using OpenAI (or local) embeddings.

Usage:
  python scripts/build_embeddings.py --model text-embedding-3-small --index-path vectors.index --map-path vector_map.json

This script:
- Loads documents from the project's DB (Postgres if DATABASE_URL set, else SQLite)
- Computes embeddings in batches
- Builds a FAISS index and writes it to disk
- Persists a JSON mapping of index position -> document id and metadata

"""
import os
import json
import time
import math
import argparse
from pathlib import Path

try:
    import openai
except Exception:
    openai = None

try:
    import numpy as np
except Exception:
    np = None

try:
    import faiss
except Exception:
    faiss = None

# DB helpers (mirror workers.tasks pattern)
import sqlite3
import psycopg2
import sys
from pathlib import Path
# Make script runnable directly (allow `from config.settings import ...` when executed)
sys.path.append(str(Path(__file__).resolve().parents[1]))
from config.settings import DB_PATH


def get_db_docs(limit=None):
    database_url = os.environ.get('DATABASE_URL')
    docs = []
    if database_url:
        conn = psycopg2.connect(database_url)
        cur = conn.cursor()
        q = "SELECT id, filename, content FROM documents"
        if limit:
            q += f" LIMIT {limit}"
        cur.execute(q)
        for r in cur.fetchall():
            docs.append({'id': r[0], 'filename': r[1], 'content': r[2] or ''})
        conn.close()
    else:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        q = "SELECT id, filename, content FROM documents"
        if limit:
            q += f" LIMIT {limit}"
        cur.execute(q)
        for r in cur.fetchall():
            docs.append({'id': r[0], 'filename': r[1], 'content': r[2] or ''})
        conn.close()
    return docs


def get_openai_embeddings(texts, model='text-embedding-3-small'):
    if openai is None:
        raise RuntimeError('openai package is not installed or not available')
    key = os.environ.get('OPENAI_API_KEY')
    if not key:
        raise RuntimeError('OPENAI_API_KEY not set in environment')

    # Use the modern OpenAI client if available
    try:
        if hasattr(openai, 'OpenAI'):
            client = openai.OpenAI(api_key=key)
            resp = client.embeddings.create(model=model, input=texts)
            return [e.embedding for e in resp.data]
        else:
            openai.api_key = key
            resp = openai.Embedding.create(model=model, input=texts)
            return [e['embedding'] for e in resp['data']]
    except Exception as e:
        raise


def build_faiss_index(embeddings, index_path, dim):
    if faiss is None or np is None:
        raise RuntimeError('faiss and numpy must be installed')
    # We'll use inner product on L2-normalized vectors (cosine similarity)
    xb = np.array(embeddings, dtype='float32')
    # Normalize
    faiss.normalize_L2(xb)
    index = faiss.IndexFlatIP(dim)
    index.add(xb)
    faiss.write_index(index, str(index_path))
    return index


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', default='text-embedding-3-small')
    parser.add_argument('--index-path', default='vectors.index')
    parser.add_argument('--map-path', default='vector_map.json')
    parser.add_argument('--meta-path', default='vector_meta.json')
    parser.add_argument('--batch-size', type=int, default=64)
    parser.add_argument('--limit', type=int, default=None)
    parser.add_argument('--local', action='store_true', help='Use a local sentence-transformers model instead of OpenAI embeddings')
    parser.add_argument('--local-model', default='all-MiniLM-L6-v2', help='Local sentence-transformers model name')

    args = parser.parse_args()

    docs = get_db_docs(limit=args.limit)
    if not docs:
        print('No documents found in DB. Run ingest/build_database first.')
        return

    print(f'Found {len(docs)} documents to embed')

    all_embeddings = []
    id_map = []

    # Decide whether to use local embeddings
    use_local_env = os.environ.get('USE_LOCAL_EMBEDDINGS') == '1'
    try_local = args.local or use_local_env
    local_model = None
    if try_local:
        try:
            from sentence_transformers import SentenceTransformer
            local_model = SentenceTransformer(args.local_model)
            print(f'Loaded local model: {args.local_model}')
        except Exception as e:
            print(f'Could not load local model {args.local_model}: {e}'); local_model = None
            if args.local:
                print('Local model requested but failed to load; aborting.')
                raise
            else:
                print('Continuing and will attempt OpenAI embeddings (if configured).')

    # Auto-fallback: if local not explicitly requested and OpenAI not available (or no key), try to use local model if installed
    if not try_local:
        openai_key = os.environ.get('OPENAI_API_KEY')
        if openai is None or not openai_key:
            try:
                from sentence_transformers import SentenceTransformer
                local_model = SentenceTransformer(args.local_model)
                try_local = True
                print(f'No OpenAI API key found; auto-using local model: {args.local_model}')
            except Exception:
                # local model not available; will require user to set OPENAI_API_KEY or install sentence-transformers
                pass

    # Batch embedding
    for i in range(0, len(docs), args.batch_size):
        batch = docs[i:i+args.batch_size]
        texts = [d['content'][:8192] for d in batch]  # truncate long docs to be safe
        print(f'Embedding batch {i}..{i+len(batch)-1} ({len(batch)} items)')
        if local_model is not None:
            # Use local sentence-transformers
            try:
                embs = local_model.encode(texts, convert_to_numpy=True, show_progress_bar=False, normalize_embeddings=True)
                embs = [e.tolist() for e in embs]
            except Exception as e:
                print(f'Local embedding failed: {e}')
                raise
        else:
            # Fall back to OpenAI embeddings
            try:
                embs = get_openai_embeddings(texts, model=args.model)
            except RuntimeError as e:
                # Helpful message if OpenAI isn't available
                raise RuntimeError(str(e) + "\nTo avoid OpenAI, install 'sentence-transformers' and run with --local or set USE_LOCAL_EMBEDDINGS=1.")

        all_embeddings.extend(embs)
        id_map.extend([d['id'] for d in batch])
        time.sleep(0.1)  # small throttle

    if not all_embeddings:
        print('No embeddings produced; aborting.')
        return

    dim = len(all_embeddings[0])
    print(f'Embedding dimension: {dim}')

    index = build_faiss_index(all_embeddings, args.index_path, dim)

    # Persist id -> doc id mapping
    mapping = {'ids': id_map}
    Path(args.map_path).write_text(json.dumps(mapping))

    meta = {'model': args.model, 'dim': dim, 'index_path': str(args.index_path), 'map_path': str(args.map_path), 'local': bool(local_model), 'local_model': args.local_model}
    Path(args.meta_path).write_text(json.dumps(meta))

    print('FAISS index built and saved')


if __name__ == '__main__':
    main()