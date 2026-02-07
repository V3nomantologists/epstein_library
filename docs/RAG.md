# Retrieval-Augmented Generation (RAG)

This project includes a local RAG implementation using OpenAI embeddings and FAISS.

Quick steps:

1. Install new dependencies:

   python -m pip install -r requirements.txt

2. Build (or rebuild) the FAISS index from documents:

   # Using OpenAI embeddings (requires OPENAI_API_KEY)
   python scripts/build_embeddings.py --model text-embedding-3-small --batch-size 64

   # Or using a local sentence-transformers model (no API key, avoids costs):
   python scripts/build_embeddings.py --local --local-model all-MiniLM-L6-v2 --batch-size 64

   You can also enable local embeddings in the Streamlit app by setting the environment variable:
   `export USE_LOCAL_EMBEDDINGS=1` (or PowerShell: `$env:USE_LOCAL_EMBEDDINGS = "1"`).

3. (Optional) Run as a background job using the worker queue:

   from Python repl or code: workers.tasks.enqueue_build_embeddings(batch_size=64)

4. Open the Streamlit app and use the RAG UI in the sidebar ("Ask documents (RAG)") to ask questions.

Notes & tips:
- The embedding step requires `OPENAI_API_KEY` in your environment or Streamlit secrets.
- The FAISS index files are saved as `vectors.index` and `vector_map.json` at the repository root.
- For large corpora you can pass `--limit` to `build_embeddings.py` for testing or tune `--batch-size`.
- To change storage to `pgvector`, a different implementation is required (we can add this on request).