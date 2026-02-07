from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from core.db import get_connection
from app import (
    retrieve_top_k,
    rag_answer,
    extract_epstein_signals,
    compute_doc_tags_for_all,
    snippet_with_highlight,
    get_summary,
)

app = FastAPI(title="Epstein Library API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok"}


def _fetch_documents():
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT id, filename, pdf_path, ai_label, doc_type, content FROM documents ORDER BY filename"
    )
    rows = cur.fetchall()
    conn.close()
    return rows


def _doc_tags(rows):
    doc_tuples = [(r[0], r[1], r[2], r[3], r[4]) for r in rows]
    tags, _ = compute_doc_tags_for_all(doc_tuples) if doc_tuples else ({}, set())
    return tags


@app.get("/filters/doc-types")
def doc_types():
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT doc_type, COUNT(*) FROM documents WHERE doc_type IS NOT NULL AND doc_type != '' GROUP BY doc_type ORDER BY COUNT(*) DESC"
    )
    rows = cur.fetchall()
    conn.close()
    return {"types": [{"doc_type": r[0], "count": r[1]} for r in rows]}


@app.get("/documents")
def list_documents(
    doc_type: Optional[str] = Query(default=None),
    epstein_only: bool = Query(default=False),
):
    rows = _fetch_documents()
    tags = _doc_tags(rows)

    documents = []
    for doc_id, filename, pdf_path, ai_label, dt, content in rows:
        if doc_type and dt != doc_type:
            continue
        signals = extract_epstein_signals(content or "")
        if epstein_only and signals["count"] == 0 and not signals["llcs"]:
            continue
        title = ai_label.strip() if ai_label else Path(filename).stem
        documents.append(
            {
                "id": doc_id,
                "title": title,
                "filename": filename,
                "doc_type": dt,
                "ai_label": ai_label,
                "epstein": {"count": signals["count"], "llcs": list(signals["llcs"])},
                "tags": tags.get(doc_id, []),
                "has_pdf": bool(pdf_path),
            }
        )

    return {"documents": documents}


@app.get("/documents/{doc_id}")
def document_detail(doc_id: int):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT id, filename, pdf_path, ai_label, doc_type, content FROM documents WHERE id = %s",
        (doc_id,),
    )
    row = cur.fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Document not found")

    doc_id, filename, pdf_path, ai_label, dt, content = row
    signals = extract_epstein_signals(content or "")
    return {
        "id": doc_id,
        "filename": filename,
        "doc_type": dt,
        "ai_label": ai_label,
        "content": content or "",
        "epstein": {"count": signals["count"], "llcs": list(signals["llcs"])},
        "has_pdf": bool(pdf_path),
    }


@app.get("/documents/{doc_id}/pdf")
def document_pdf(doc_id: int):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT pdf_path FROM documents WHERE id = %s", (doc_id,))
    row = cur.fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Document not found")

    pdf_path = row[0]
    if not pdf_path:
        raise HTTPException(status_code=404, detail="PDF not available for this document")

    path = Path(pdf_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail="PDF file is missing on disk")

    return FileResponse(path, media_type="application/pdf", filename=path.name)


@app.get("/search")
def search(
    query: str,
    top_k: int = Query(default=30, ge=1, le=200),
    doc_type: Optional[str] = Query(default=None),
):
    hits = retrieve_top_k(query, top_k=top_k)
    if not hits:
        return {"results": []}

    # Look up doc types for hits when a filter is requested
    doc_type_map = {}
    if doc_type:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            "SELECT id, doc_type FROM documents WHERE id = ANY(%s)",
            ([h["doc_id"] for h in hits],),
        )
        for d_id, dt in cur.fetchall():
            doc_type_map[d_id] = dt
        conn.close()

    results = []
    for h in hits:
        dt = doc_type_map.get(h["doc_id"], h.get("doc_type"))
        if doc_type and dt != doc_type:
            continue
        text = h.get("chunk_text") or ""
        results.append(
            {
                "doc_id": h["doc_id"],
                "chunk_id": h["chunk_id"],
                "filename": h["filename"],
                "ai_label": h.get("ai_label"),
                "doc_type": dt,
                "snippet_html": snippet_with_highlight(text, query, radius=400),
                "summary": get_summary(text),
                "mentions": text.lower().count(query.lower()) if query else 0,
                "epstein_count": h.get("epstein_count", 0),
                "score": h.get("hybrid_score", h.get("score", 0)),
            }
        )

    return {"results": results}


@app.post("/rag")
def rag(body: dict):
    query = (body or {}).get("query", "").strip()
    top_k = (body or {}).get("top_k", 10)
    if not query:
        raise HTTPException(status_code=400, detail="Query is required")

    answer, sources = rag_answer(query, top_k=top_k)
    return {"answer": answer, "sources": sources}


# Run with: uvicorn api:app --reload --port 8000
