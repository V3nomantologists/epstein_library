"""Hybrid search combining FAISS vector similarity and SQLite FTS5 keyword search.

Usage:
  python scripts/hybrid_search.py --query "your question" --topk 5 --topf 5

Outputs ranked JSON results including chunk_id, filename, score, snippet.
"""
import argparse
import json
import os
import sqlite3
from pathlib import Path
import numpy as np

# Allow imports from project
import sys
sys.path.append(str(Path(__file__).resolve().parents[1]))
from config.settings import DB_PATH


def load_faiss(index_path='vectors.index', map_path='vector_map.json'):
    try:
        import faiss
    except Exception:
        raise RuntimeError('faiss not installed')
    if not Path(index_path).exists() or not Path(map_path).exists():
        raise RuntimeError('Index or mapping not found; run chunk_and_index with --embed first')
    idx = faiss.read_index(str(index_path))
    mapping = json.loads(Path(map_path).read_text())
    ids = mapping.get('ids', [])
    return idx, ids


def embed_query_openai(query, model='text-embedding-3-small'):
    try:
        import openai
    except Exception:
        raise RuntimeError('openai package required for OpenAI embeddings')
    key = os.environ.get('OPENAI_API_KEY')
    if not key:
        raise RuntimeError('OPENAI_API_KEY not set')
    if hasattr(openai, 'OpenAI'):
        client = openai.OpenAI(api_key=key)
        resp = client.embeddings.create(model=model, input=[query])
        return np.array(resp.data[0].embedding, dtype='float32')
    else:
        openai.api_key = key
        resp = openai.Embedding.create(model=model, input=[query])
        return np.array(resp['data'][0]['embedding'], dtype='float32')


def embed_query_local(query, model_name='all-MiniLM-L6-v2'):
    from sentence_transformers import SentenceTransformer
    model = SentenceTransformer(model_name)
    emb = model.encode([query], convert_to_numpy=True, normalize_embeddings=True)
    return emb[0]


def fts_search(query, top_f=5):
    """Return top FTS matches along with a simple occurrence-based score."""
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ? LIMIT ?", (query, top_f*5))
    rows = cur.fetchall()
    results = []
    # post-score by counting occurrences of query tokens in the actual chunk text
    tokens = [t.lower() for t in query.split() if t.strip()]
    for r in rows:
        cid = r[0]
        cur.execute('SELECT text FROM chunks WHERE id=?', (cid,))
        row = cur.fetchone()
        text = (row[0] or '').lower() if row else ''
        # simple occurrence count
        cnt = 0
        for t in tokens:
            cnt += text.count(t)
        if cnt == 0:
            # fallback to 1 if matched but no simple token counts found
            cnt = 1
        # create snippet
        snippet = (text[:500] + '...') if len(text) > 500 else text
        results.append({'chunk_id': cid, 'snippet': snippet, 'score': float(cnt)})
    conn.close()
    # sort by score desc and return top_f
    results = sorted(results, key=lambda x: x['score'], reverse=True)[:top_f]
    return results


def faiss_search(query_emb, top_k=5, index_path='vectors.index', map_path='vector_map.json'):
    import faiss
    idx, ids = load_faiss(index_path=index_path, map_path=map_path)
    q = np.array([query_emb], dtype='float32')
    faiss.normalize_L2(q)
    D, I = idx.search(q, top_k)
    dlist = D[0].tolist()
    ilist = I[0].tolist()
    out = []
    for score, pos in zip(dlist, ilist):
        if pos < 0 or pos >= len(ids):
            continue
        chunk_id = ids[pos]
        out.append({'chunk_id': chunk_id, 'score': float(score)})
    return out


def fetch_chunk_metadata(chunk_ids):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    placeholders = ','.join(['?']*len(chunk_ids))
    cur.execute(f"SELECT id, filename, chunk_index, text FROM chunks WHERE id IN ({placeholders})", tuple(chunk_ids))
    rows = {r[0]: {'filename': r[1], 'chunk_index': r[2], 'text': r[3]} for r in cur.fetchall()}
    conn.close()
    return rows


def merge_and_rerank(vec_res, fts_res, alpha=0.6):
    """Merge vector and FTS results using normalized scores. alpha weights vector similarity.

    vec_res: [{'chunk_id', 'score'}], scores are inner-product / cosine (normalized by FAISS)
    fts_res: [{'chunk_id', 'score'}], scores are occurrence counts
    """
    if not vec_res and not fts_res:
        return []

    vec_scores = {r['chunk_id']: max(0.0, r.get('score', 0.0)) for r in vec_res}
    fts_scores = {r['chunk_id']: r.get('score', 0.0) for r in fts_res}

    # Normalize separately to [0,1]
    def normalize(d):
        if not d:
            return {}
        mx = max(d.values())
        mn = min(d.values())
        rng = mx - mn if mx != mn else mx
        if rng == 0:
            return {k: (v / mx if mx != 0 else 0.0) for k, v in d.items()}
        return {k: (v - mn) / rng for k, v in d.items()}

    nvec = normalize(vec_scores)
    nfts = normalize(fts_scores)

    # Aggregate
    all_ids = set(list(nvec.keys()) + list(nfts.keys()))
    combined = []
    for cid in all_ids:
        v = nvec.get(cid, 0.0)
        f = nfts.get(cid, 0.0)
        score = alpha * v + (1 - alpha) * f
        combined.append({'chunk_id': cid, 'score': score})

    # Final normalization
    if not combined:
        return []
    max_s = max([c['score'] for c in combined])
    if max_s > 0:
        for c in combined:
            c['score'] = c['score'] / max_s

    ranked = sorted(combined, key=lambda x: x['score'], reverse=True)
    return ranked


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--query', required=True)
    parser.add_argument('--topk', type=int, default=5)
    parser.add_argument('--topf', type=int, default=5)
    parser.add_argument('--local', action='store_true', help='Use local sentence-transformers for query embedding')
    parser.add_argument('--local-model', default='all-MiniLM-L6-v2')
    args = parser.parse_args()

    # embeddings
    if args.local:
        q_emb = embed_query_local(args.query, model_name=args.local_model)
    else:
        q_emb = embed_query_openai(args.query)

    vec_res = faiss_search(q_emb, top_k=args.topk)
    fts_res = fts_search(args.query, top_f=args.topf)
    merged = merge_and_rerank(vec_res, fts_res)
    top_ids = [r['chunk_id'] for r in merged[: max(len(merged), args.topk)]]
    metadata = fetch_chunk_metadata(top_ids) if top_ids else {}

    out = []
    for r in merged[:args.topk]:
        cid = r['chunk_id']
        meta = metadata.get(cid, {})
        out.append({'chunk_id': cid, 'filename': meta.get('filename'), 'chunk_index': meta.get('chunk_index'), 'score': r['score'], 'snippet': (meta.get('text','')[:500] if meta else '')})

    print(json.dumps({'query': args.query, 'results': out}, indent=2))


if __name__ == '__main__':
    main()
