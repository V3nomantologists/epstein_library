"""Chunk documents and optionally build embeddings + FAISS index.

Usage:
  python scripts/chunk_and_index.py --chunk-size 700 --overlap 100 --embed --local --local-model all-MiniLM-L6-v2

This script:
- Creates a `chunks` table in the project's DB and inserts text chunks (idempotent by checksum)
- Optionally computes embeddings for new chunks (local or OpenAI)
- Builds a FAISS index and writes `vectors.index` and `vector_map.json`

"""
import argparse
import sqlite3
import os
import json
import hashlib
import time
from pathlib import Path
from datetime import datetime

# allow running as script
import sys
sys.path.append(str(Path(__file__).resolve().parents[1]))
from config.settings import DB_PATH


def sha256(s: str) -> str:
    return hashlib.sha256(s.encode('utf-8')).hexdigest()


def tokenize_text(text: str, use_tiktoken_model: str | None = None):
    """Return list of token ids or tokens. Prefer tiktoken if available, else fallback to whitespace tokens."""
    try:
        if use_tiktoken_model is not None:
            import tiktoken
            enc = tiktoken.encoding_for_model(use_tiktoken_model)
            toks = enc.encode(text)
            return toks
    except Exception:
        pass
    # Fallback: return words (approximate)
    return text.split()


def detokenize(tokens) -> str:
    # tokens may be ints (tiktoken) or strings (words)
    if not tokens:
        return ''
    if isinstance(tokens[0], int):
        try:
            import tiktoken
            # we don't know model; use default utf-8 decode via encoding for gpt2
            enc = tiktoken.get_encoding('gpt2')
            return enc.decode(tokens)
        except Exception:
            return ' '.join(str(t) for t in tokens)
    else:
        return ' '.join(tokens)


def chunk_tokens(tokens, chunk_size, overlap):
    stepsize = max(1, chunk_size - overlap)
    chunks = []
    for i in range(0, len(tokens), stepsize):
        chunk = tokens[i:i+chunk_size]
        if not chunk:
            break
        chunks.append(chunk)
        if i + chunk_size >= len(tokens):
            break
    return chunks


def ensure_chunks_table(conn: sqlite3.Connection):
    cur = conn.cursor()
    # Use executescript with a dedented SQL string to avoid indentation-related parsing issues
    cur.executescript("""
CREATE TABLE IF NOT EXISTS chunks(
    id INTEGER PRIMARY KEY,
    doc_id TEXT,
    filename TEXT,
    page INTEGER,
    chunk_index INTEGER,
    text TEXT,
    token_count INTEGER,
    checksum TEXT UNIQUE,
    created_at TIMESTAMP
);
""")
    conn.commit()


def insert_chunk(conn: sqlite3.Connection, doc_id, filename, page, chunk_index, text, token_count, checksum):
    cur = conn.cursor()
    # idempotent by checksum
    cur.execute("SELECT id FROM chunks WHERE checksum=?", (checksum,))
    row = cur.fetchone()
    if row:
        return row[0]
    cur.execute(
        "INSERT INTO chunks (doc_id, filename, page, chunk_index, text, token_count, checksum, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (doc_id, filename, page, chunk_index, text, token_count, checksum, datetime.utcnow())
    )
    conn.commit()
    return cur.lastrowid


def get_documents(conn: sqlite3.Connection):
    cur = conn.cursor()
    cur.execute("SELECT id, filename, content FROM documents")
    return cur.fetchall()


def build_faiss_index(embeddings, index_path, dim):
    import numpy as np
    import faiss
    xb = np.array(embeddings, dtype='float32')
    # normalize
    faiss.normalize_L2(xb)
    index = faiss.IndexFlatIP(dim)
    index.add(xb)
    faiss.write_index(index, str(index_path))
    return index


def get_openai_embeddings(texts, model='text-embedding-3-small'):
    try:
        import openai
    except Exception as e:
        raise RuntimeError('openai package is required for OpenAI embeddings') from e
    key = os.environ.get('OPENAI_API_KEY')
    if not key:
        raise RuntimeError('OPENAI_API_KEY not set in environment')
    if hasattr(openai, 'OpenAI'):
        client = openai.OpenAI(api_key=key)
        resp = client.embeddings.create(model=model, input=texts)
        return [e.embedding for e in resp.data]
    else:
        openai.api_key = key
        resp = openai.Embedding.create(model=model, input=texts)
        return [e['embedding'] for e in resp['data']]


def get_local_embeddings(texts, model_name='all-MiniLM-L6-v2'):
    from sentence_transformers import SentenceTransformer
    m = SentenceTransformer(model_name)
    embs = m.encode(texts, convert_to_numpy=True, normalize_embeddings=True)
    return [e.tolist() for e in embs]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--chunk-size', type=int, default=700)
    parser.add_argument('--overlap', type=int, default=100)
    parser.add_argument('--embed', action='store_true', help='Compute embeddings and build FAISS index')
    parser.add_argument('--local', action='store_true', help='Use local sentence-transformers for embeddings')
    parser.add_argument('--local-model', default='all-MiniLM-L6-v2')
    parser.add_argument('--model', default='text-embedding-3-small')
    parser.add_argument('--index-path', default='vectors.index')
    parser.add_argument('--map-path', default='vector_map.json')
    parser.add_argument('--limit', type=int, default=None)
    parser.add_argument('--tiktoken-model', default=None, help='Model name for tiktoken to estimate tokens')
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    ensure_chunks_table(conn)

    docs = get_documents(conn)
    if args.limit:
        docs = docs[:args.limit]

    print(f'Found {len(docs)} documents to chunk')

    new_chunk_ids = []
    for doc in docs:
        doc_id, filename, content = doc
        content = content or ''
        tokens = tokenize_text(content, use_tiktoken_model=args.tiktoken_model)
        token_count = len(tokens)
        if token_count == 0:
            continue
        chunks_tokens = chunk_tokens(tokens, args.chunk_size, args.overlap)
        for ci, ctoks in enumerate(chunks_tokens):
            text = detokenize(ctoks)
            checksum = sha256(text)
            cid = insert_chunk(conn, doc_id, filename, None, ci, text, len(ctoks), checksum)
            new_chunk_ids.append(cid)

    print(f'Inserted/identified {len(new_chunk_ids)} chunks')

    if args.embed and new_chunk_ids:
        # Fetch chunk texts in order
        cur = conn.cursor()
        cur.execute('SELECT id, text FROM chunks WHERE id IN ({})'.format(','.join(['?']*len(new_chunk_ids))), tuple(new_chunk_ids))
        rows = cur.fetchall()
        ids = [r[0] for r in rows]
        texts = [r[1][:8192] for r in rows]

        # compute embeddings in batches
        batch_size = 64
        all_embs = []
        id_map = []
        for i in range(0, len(texts), batch_size):
            batch_texts = texts[i:i+batch_size]
            print(f'Embedding batch {i}..{i+len(batch_texts)-1} ({len(batch_texts)} items)')
            if args.local:
                embs = get_local_embeddings(batch_texts, model_name=args.local_model)
            else:
                embs = get_openai_embeddings(batch_texts, model=args.model)
            all_embs.extend(embs)
            id_map.extend(ids[i:i+len(batch_texts)])
            time.sleep(0.1)

        if not all_embs:
            print('No embeddings produced; aborting index build')
            return

        dim = len(all_embs[0])
        print(f'Embedding dim: {dim}')
        index = build_faiss_index(all_embs, args.index_path, dim)

        mapping = {'ids': id_map}
        Path(args.map_path).write_text(json.dumps(mapping))
        Path('vector_meta.json').write_text(json.dumps({'dim': dim, 'local': args.local, 'model': args.local_model if args.local else args.model}))

        print('FAISS index and mapping written')


if __name__ == '__main__':
    main()
