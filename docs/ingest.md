# Ingestion: simplified batch design (current)

This project now uses a **single-machine, batch-oriented** ingestion pipeline
designed for a large, mostly static corpus.

Key characteristics
- Offline batch processing (no Redis/RQ/worker containers required).
- Deterministic, restartable ingestion using SQLite as the primary metadata store.
- CPU-only embeddings via `sentence-transformers`.
- FAISS index stored on disk under `index/`.

Main entrypoints

- `python ingest.py`
	- Walks `data/raw/` for PDFs.
	- Extracts text from PDFs.
	- Chunks text into overlapping windows.
	- Computes embeddings and stores them in SQLite.
	- Builds or rebuilds a FAISS index on disk.

- `python query.py "your query" --k 10`
	- Loads the FAISS index and associated SQLite metadata.
	- Embeds the query text.
	- Returns the top-k matching chunks and their source document paths.

Legacy design (deprecated)

The previous two-phase, Redis/RQ-based ingestion with Postgres and worker
containers is now considered **legacy** and is no longer required for the
default workflow. The code remains in the repository for historical
reference but should not be used for new development unless explicitly
needed.
