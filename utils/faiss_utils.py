from __future__ import annotations

from pathlib import Path
from typing import Tuple

import faiss
import numpy as np

from config import FAISS_INDEX_PATH, FAISS_META_PATH, EMBEDDING_DIM, EMBEDDING_MODEL_NAME, EMBEDDING_MODEL_VERSION


def train_ivf_pq(x_train: np.ndarray, nlist: int = 4096, m: int = 64, nbits: int = 8) -> faiss.IndexIVFPQ:
    """Train an IVF+PQ index on a sample of vectors.

    x_train: float32 array of shape (n_train, dim), L2-normalized.
    """
    dim = x_train.shape[1]
    quantizer = faiss.IndexFlatL2(dim)
    index = faiss.IndexIVFPQ(quantizer, dim, nlist, m, nbits)
    index.train(x_train)
    return index


def build_index(x: np.ndarray, ids: np.ndarray, nlist: int = 4096, m: int = 64, nbits: int = 8) -> faiss.IndexIVFPQ:
    """Build an IVF+PQ index for all vectors x with given ids (for sanity)."""
    if x.dtype != np.float32:
        x = x.astype("float32")
    faiss.normalize_L2(x)

    # Sample for training if needed
    n_train = min(100_000, x.shape[0])
    x_train = x[np.random.choice(x.shape[0], n_train, replace=False)] if x.shape[0] > n_train else x

    index = train_ivf_pq(x_train, nlist=nlist, m=m, nbits=nbits)
    index.add(x)
    return index


def save_index(index: faiss.Index, next_faiss_pos: int, dim: int, total: int) -> None:
    """Persist FAISS index and metadata to disk."""
    FAISS_INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
    faiss.write_index(index, str(FAISS_INDEX_PATH))

    meta = {
        "dim": dim,
        "total_vectors": total,
        "next_faiss_pos": next_faiss_pos,
        "model_name": EMBEDDING_MODEL_NAME,
        "model_version": EMBEDDING_MODEL_VERSION,
    }
    import json

    with open(FAISS_META_PATH, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)


def load_index() -> Tuple[faiss.Index, dict]:
    import json

    if not FAISS_INDEX_PATH.exists() or not FAISS_META_PATH.exists():
        raise RuntimeError("FAISS index or metadata not found; run ingest.py to build it.")

    index = faiss.read_index(str(FAISS_INDEX_PATH))
    with open(FAISS_META_PATH, "r", encoding="utf-8") as f:
        meta = json.load(f)
    return index, meta
