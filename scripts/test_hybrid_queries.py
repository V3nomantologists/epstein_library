"""Run hybrid search components (FAISS, FTS, merge) on a list of queries and report overlap and top results.

Usage:
  python scripts/test_hybrid_queries.py
"""
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).resolve().parents[1]))
from scripts.hybrid_search import embed_query_local, faiss_search, fts_search, merge_and_rerank, fetch_chunk_metadata

QUERIES = [
    "Jeffrey Epstein",
    "Ghislaine Maxwell",
    "settlement agreement",
    "transferred money",
    "1999"
]

TOPK = 5
TOPF = 10

for q in QUERIES:
    print('\n' + '='*80)
    print(f'Query: {q}')

    q_emb = embed_query_local(q)
    vec = faiss_search(q_emb, top_k=TOPK*2)  # more to see spread
    fts = fts_search(q, top_f=TOPF)

    vec_ids = [r['chunk_id'] for r in vec]
    fts_ids = [r['chunk_id'] for r in fts]
    merged = merge_and_rerank(vec, fts, alpha=0.6)
    merged_ids = [r['chunk_id'] for r in merged]

    overlap = set(vec_ids) & set(fts_ids)
    print(f'VEC top ids: {vec_ids}')
    print(f'FTS top ids: {fts_ids}')
    print(f'Overlap (vec ∩ fts): {len(overlap)} / {min(len(vec_ids), len(fts_ids))} -> {sorted(list(overlap))}')

    # Show merged top results (top 5)
    top5 = merged[:TOPK]
    meta = fetch_chunk_metadata([r['chunk_id'] for r in top5]) if top5 else {}
    print('\nMerged Top Results:')
    for r in top5:
        cid = r['chunk_id']
        m = meta.get(cid, {})
        snippet = (m.get('text','')[:300]).replace('\n',' ')
        print(f"- cid={cid}, score={r['score']:.3f}, file={m.get('filename')}, idx={m.get('chunk_index')}, snippet='{snippet[:200]}...'")

    # Simple score distribution analysis
    scores = [r['score'] for r in merged]
    if scores:
        print('\nScores: min={:.3f}, max={:.3f}, mean={:.3f}'.format(min(scores), max(scores), sum(scores)/len(scores)))

print('\nDone')
