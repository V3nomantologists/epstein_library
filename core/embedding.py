"""
Embedding utilities for document ingestion and FAISS index management.
"""
from typing import List, Any
import numpy as np
import os


def get_openai_embeddings(texts: list, model: str = 'text-embedding-3-small') -> list:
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


def get_local_embeddings(texts: list, model_name: str = 'all-MiniLM-L6-v2') -> list:
    from sentence_transformers import SentenceTransformer
    m = SentenceTransformer(model_name)
    embs = m.encode(texts, convert_to_numpy=True, normalize_embeddings=True)
    return [e.tolist() for e in embs]


def build_faiss_index(embeddings: List[Any], dim: int):
    import faiss
    xb = np.array(embeddings, dtype='float32')
    faiss.normalize_L2(xb)
    index = faiss.IndexFlatIP(dim)
    index.add(xb)
    return index


def save_faiss_index(index, index_path: str, ids: list, map_path: str):
    import faiss
    import json
    faiss.write_index(index, str(index_path))
    mapping = {'ids': ids}
    with open(map_path, 'w', encoding='utf-8') as f:
        json.dump(mapping, f)


def load_faiss_index(index_path: str, map_path: str):
    import faiss
    import json
    from pathlib import Path
    if not Path(index_path).exists() or not Path(map_path).exists():
        raise RuntimeError('Index or mapping not found; run FAISS rebuild first')
    idx = faiss.read_index(str(index_path))
    mapping = json.loads(Path(map_path).read_text())
    ids = mapping.get('ids', [])
    return idx, ids
