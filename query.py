from __future__ import annotations

from pathlib import Path
from typing import List, Tuple

import numpy as np

from config import EMBEDDING_DIM
from utils import embeddings as emb_utils
from utils.faiss_utils import load_index
from utils.sqlite_db import get_conn


def search(query: str, k: int = 10) -> List[Tuple[str, str, float]]:
    """Return a list of (doc_path, chunk_text, score) for the query."""
    index, meta = load_index()

    q_emb = emb_utils.encode_texts([query])
    if q_emb.shape[1] != EMBEDDING_DIM:
        raise RuntimeError("Query embedding dim mismatch with FAISS index")

    D, I = index.search(q_emb, k)
    scores = D[0].tolist()
    idxs = I[0].tolist()

    # Map FAISS positions back to chunk_ids
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT chunk_id, faiss_index_pos FROM vectors WHERE faiss_index_pos IN ({})".format(
                ",".join("?" for _ in idxs)
            ),
            tuple(int(i) for i in idxs),
        )
        rows = cur.fetchall()

        pos_to_chunk = {r[1]: r[0] for r in rows}

        # Fetch chunk text and document path
        results: List[Tuple[str, str, float]] = []
        for pos, score in zip(idxs, scores):
            chunk_id = pos_to_chunk.get(pos)
            if chunk_id is None:
                continue
            cur.execute(
                "SELECT c.text, d.path FROM chunks c JOIN documents d ON c.doc_id = d.id WHERE c.id = ?",
                (int(chunk_id),),
            )
            row = cur.fetchone()
            if not row:
                continue
            chunk_text, doc_path = row
            results.append((doc_path, chunk_text, float(score)))

    return results


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Query FAISS index and return matching chunks")
    parser.add_argument("query", help="Query text")
    parser.add_argument("--k", type=int, default=10, help="Number of results to return")
    args = parser.parse_args()

    hits = search(args.query, k=args.k)
    for i, (path, text, score) in enumerate(hits, start=1):
        print(f"#{i} score={score:.4f} path={path}")
        print(text[:500].replace("\n", " "))
        print("-" * 80)


if __name__ == "__main__":
    main()
