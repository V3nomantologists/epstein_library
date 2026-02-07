from typing import List

import numpy as np
from sentence_transformers import SentenceTransformer

from config import EMBEDDING_MODEL_NAME


_model: SentenceTransformer | None = None


def _get_model() -> SentenceTransformer:
    global _model
    if _model is None:
        _model = SentenceTransformer(EMBEDDING_MODEL_NAME)
    return _model


def encode_texts(texts: List[str]) -> np.ndarray:
    """Return L2-normalized embeddings for texts as a 2D float32 array."""
    if not texts:
        return np.zeros((0, 0), dtype="float32")
    model = _get_model()
    embs = model.encode(texts, convert_to_numpy=True, normalize_embeddings=True)
    return embs.astype("float32")
