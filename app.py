import streamlit as st
import base64
from pathlib import Path

import os
import html
import re
import io
import time
from io import BytesIO

from core.db import get_connection

# Optional PDF page-count support using pypdf (if installed)
try:
    from pypdf import PdfReader
except Exception:
    PdfReader = None

# pdf2image + pillow for previews
try:
    from pdf2image import convert_from_bytes
except Exception:
    convert_from_bytes = None

# OpenAI usage: only run if API key provided via env var or Streamlit secrets
try:
    import openai
except Exception:
    openai = None

def main():
    st.set_page_config(layout="wide")

    # Global UI styling for a cleaner research look
    st.markdown(
        """
        <style>
        .block-container {
            max-width: 1400px;
            padding-top: 1.5rem;
            padding-bottom: 2rem;
        }
        /* Optional: soften default Streamlit chrome */
        #MainMenu {visibility: hidden;}
        footer {visibility: hidden;}

        /* Research-style polish */
        h1, h2, h3, h4 {
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
            letter-spacing: 0.01em;
        }

        /* Card-like containers for results */
        .result-card {
            border-radius: 6px;
            border: 1px solid #d0d7de;
            padding: 0.9rem 1rem;
            margin-bottom: 0.75rem;
            background: #ffffff;
            transition: box-shadow 0.15s ease, border-color 0.15s ease, transform 0.05s ease;
        }
        .result-card:hover {
            box-shadow: 0 4px 12px rgba(15, 23, 42, 0.12);
            border-color: #2563eb;
            transform: translateY(-1px);
        }

        /* RAG panel background */
        .rag-panel {
            background: #f8fafc;
            border-radius: 6px;
            padding: 0.75rem 0.85rem;
            border: 1px solid #e2e8f0;
        }

        /* Buttons */
        .stButton>button {
            border-radius: 999px;
            border: 1px solid #cbd5f5;
            padding: 0.35rem 0.9rem;
            font-size: 0.9rem;
            transition: background 0.12s ease, box-shadow 0.12s ease, transform 0.05s ease;
        }
        .stButton>button:hover {
            background: #2563eb;
            color: #ffffff;
            box-shadow: 0 3px 10px rgba(37, 99, 235, 0.35);
            transform: translateY(-1px);
        }

        /* Multi-select + inputs */
        .stMultiSelect, .stTextInput, .stNumberInput {
            font-size: 0.9rem;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    # Default to local embeddings for RAG so query vectors match the
    # FAISS index built with the local sentence-transformers model.
    os.environ.setdefault("USE_LOCAL_EMBEDDINGS", "1")

    # Postgres is the single source of truth; require DATABASE_URL
    try:
        conn = get_connection()
        cur = conn.cursor()
    except Exception as e:
        st.error(f"Postgres connection failed (DATABASE_URL): {e}")
        st.stop()

    # Ensure App-facing schema columns exist (doc_type, type_source).
    # This is idempotent and safe on already-migrated databases.
    try:
        cur.execute("ALTER TABLE documents ADD COLUMN IF NOT EXISTS doc_type TEXT")
        cur.execute("ALTER TABLE documents ADD COLUMN IF NOT EXISTS type_source TEXT")
        conn.commit()
    except Exception as e:
        # Don't hard-fail the app if this minor migration step fails.
        conn.rollback()
        st.warning(f"Schema check for documents table partially failed: {e}")

    # --- FAISS index auto-load/rebuild logic ---
    # Keep this silent in the UI unless something is fatally wrong.
    from pathlib import Path
    import subprocess
    index_path = os.environ.get('FAISS_INDEX_PATH', 'vectors.index')
    map_path = os.environ.get('FAISS_MAP_PATH', 'vector_map.json')
    if not (Path(index_path).exists() and Path(map_path).exists()):
        try:
            subprocess.run(['python', 'scripts/rebuild_faiss.py'], check=True)
        except Exception as e:
            st.error(f'Semantic search index is unavailable: {e}')

    st.title("Epstein Document Search")

    # Top-of-page filters & settings (no sidebar)
    try:
        cur.execute("SELECT doc_type, COUNT(*) FROM documents GROUP BY doc_type ORDER BY COUNT(*) DESC")
        type_rows = cur.fetchall()
        display_options = [f"{r[0]} ({r[1]})" for r in type_rows if r[0]]
        display_map = {f"{r[0]} ({r[1]})": r[0] for r in type_rows if r[0]}
    except Exception:
        display_options = []
        display_map = {}

    with st.expander("Filters & settings", expanded=True):
        c1, c2, c3, c4 = st.columns([2, 2, 1.5, 1.8])
        with c1:
            selected_displays = st.multiselect("Document type", options=display_options, help="Filter the corpus by document type.")
        with c2:
            preview_pages = st.number_input(
                "Preview pages",
                min_value=1,
                max_value=5,
                value=2,
                help="How many pages to render as thumbnails for PDF previews.",
            )
        with c3:
            embed_threshold = (
                st.number_input(
                    "Inline size (KB)",
                    min_value=100,
                    max_value=5000,
                    value=2000,
                    help="Files larger than this will open in a separate viewer.",
                )
                * 1024
            )

        show_grouped = st.checkbox(
            "Show grouped by type",
            value=False,
            help="Display documents grouped by type in the main view.",
        )

        with c4:
            st.markdown("**Epstein focus**")
            boost_epstein = st.checkbox(
                "Boost Epstein-related docs",
                value=True,
                help="When enabled, search and retrieval rank documents mentioning Epstein entities higher.",
            )
            epstein_only = st.checkbox(
                "Only docs mentioning Epstein",
                value=False,
                help="Show only documents that explicitly mention Epstein, his companies, or close associates.",
            )

    # Map back to internal doc_type values; empty list => no filter (show all types)
    selected_types = [display_map[d] for d in selected_displays] if selected_displays else []

    # Main layout: left = RAG assistant, right = search + document browser
    col_rag, col_main = st.columns([1.2, 2.8])

    # ---------------- RAG assistant (left column) ----------------
    with col_rag:
        st.markdown("<div class='rag-panel'>", unsafe_allow_html=True)
        st.subheader("Ask the corpus (RAG)")
        rag_query = st.text_input("Ask a question about the documents", key="rag_query")
        rag_top_k = st.number_input("Top K retrieved docs", min_value=1, max_value=50, value=20, key="rag_top_k")

        if st.button("Ask documents", key="ask_rag"):
            if not rag_query.strip():
                st.error("Please enter a question.")
            else:
                with st.spinner("Searching and generating answer..."):
                    try:
                        answer, sources = rag_answer(rag_query, top_k=rag_top_k)
                        st.session_state["rag_answer"] = answer
                        st.session_state["rag_sources"] = sources
                        st.session_state["rag_last_query"] = rag_query
                    except Exception as e:
                        st.error(f"RAG failed: {e}")

        # Render last RAG answer (if any), so it stays visible while browsing
        if "rag_answer" in st.session_state:
            st.markdown("**Last question:** " + st.session_state.get("rag_last_query", ""))
            st.markdown("**Answer:**")
            st.markdown(st.session_state["rag_answer"])

            sources = st.session_state.get("rag_sources") or []
            if sources:
                st.markdown("**Sources (click to open document):**")
                from pathlib import Path as _RagPath
                for s in sources:
                    name = _RagPath(s).name
                    label = _RagPath(s).stem
                    if st.button(label, key=f"rag_src_{name}"):
                        # Defer selection to the main column via session_state
                        st.session_state["rag_selected_filename"] = name

        st.markdown("</div>", unsafe_allow_html=True)

    # ---------------- Search + document browser (right column) ----------------
    with col_main:
        # Live search input (updates in session_state)
        st.text_input(
            "Search documents",
            key="query_input",
            placeholder="Search across Epstein-related documents, companies, people, and topics...",
        )
        query = st.session_state.get("query_input", "").strip()

        # Search currently uses FAISS + Postgres chunks as the retrieval layer
        search_mode = "Semantic (FAISS over chunks)"

        # Document browser: allows users to pick a document and view metadata or the original PDF
        cur.execute("SELECT id, filename, pdf_path, ai_label, doc_type, content FROM documents ORDER BY filename")
        docs_raw = cur.fetchall()

        # Optionally filter to only documents that mention Epstein or related entities.
        docs = []
        epstein_signals = {}
        for row in docs_raw:
            doc_id, filename, pdf_path, ai_label, doc_type, content = row
            sig = extract_epstein_signals(content or "")
            epstein_signals[doc_id] = sig
            if 'epstein_only' in locals() and epstein_only and sig["count"] == 0 and not sig["llcs"]:
                continue
            docs.append((doc_id, filename, pdf_path, ai_label, doc_type))

        # Pre-compute semantic tags for all documents: based on doc_type and AI label.
        doc_tags = {}
        frequent_tags = set()
        if docs:
            doc_tags, frequent_tags = compute_doc_tags_for_all(docs)

    if docs:
        # Build display labels that strip `.txt` while keeping labels unique in case of collisions
        labels = []
        label_map = {}
        counts = {}
        # Build mapping from filenames to display labels (for cross-panel selection)
        filename_to_label = {}

        for doc in docs:
            _, filename, _, _, _ = doc
            stem = Path(filename).stem
            counts[stem] = counts.get(stem, 0) + 1

        # If the user requested grouped view, render documents grouped by type
        if 'show_grouped' in locals() and show_grouped:
            st.header("Documents grouped by type")
            # Determine which types to show
            types_to_show = selected_types if selected_types else [r[0] for r in cur.execute("SELECT DISTINCT doc_type FROM documents WHERE doc_type IS NOT NULL AND doc_type != '' ORDER BY doc_type").fetchall()]
            for t in types_to_show:
                cur.execute("SELECT id, filename, ai_label FROM documents WHERE doc_type = ? ORDER BY filename", (t,))
                rows = cur.fetchall()
                st.subheader(f"{t} — {len(rows)}")
                for r in rows:
                    st.markdown(f"**{Path(r[1]).stem}** — {r[2] or ''}")
            # After grouped view, don't also show the per-document browser
            st.stop()

        for doc in docs:
            # Unpack ai_label stored in DB
            doc_id, filename, pdf_path, ai_label, doc_type = doc
            # Filter by selected_types if chosen (multi-select)
            if selected_types and (not doc_type or doc_type not in selected_types):
                continue

            stem = Path(filename).stem
            base_label = stem if counts[stem] == 1 else f"{stem} ({filename})"

            # Append persistent ai_label if present (shortened to keep dropdown compact)
            if ai_label and ai_label.strip():
                short_label = ai_label if len(ai_label) <= 60 else ai_label[:57] + "..."
                final_label = f"{base_label} — {short_label}"
            else:
                final_label = base_label

            # Append doc type to the display label if present
            if doc_type and doc_type.strip():
                final_label = f"{final_label} [{doc_type}]"

            labels.append(final_label)
            label_map[final_label] = doc
            filename_to_label[Path(filename).name] = final_label

        # If RAG panel requested a specific filename, select it here
        requested_from_rag = st.session_state.get("rag_selected_filename")
        if requested_from_rag:
            target_label = filename_to_label.get(requested_from_rag)
            if target_label:
                st.session_state["doc_browser"] = target_label

        doc_options = ["-- Select a document --"] + labels
        selected_doc = st.selectbox("Browse documents", doc_options, key="doc_browser")

        if selected_doc and selected_doc != "-- Select a document --":
            # Map the selected (display) label back to the doc tuple
            doc_id, filename, pdf_path, ai_label, doc_type = label_map[selected_doc]

            # Prefer AI label as human-readable title, with coded filename as a secondary caption
            display_title = ai_label.strip() if ai_label and ai_label.strip() else Path(filename).stem

            # Lay out a two-pane view: metadata + text on the left, PDF viewer on the right
            doc_col_left, doc_col_right = st.columns([2.2, 2.0])

            with doc_col_left:
                st.subheader(display_title)
                st.caption(Path(filename).stem)

                # Show type and any discovered tags
                if doc_type and doc_type.strip():
                    st.caption(f"Type: {doc_type}")
                tags_for_doc = doc_tags.get(doc_id) if 'doc_tags' in locals() else []
                if tags_for_doc:
                    chips = " ".join(
                        f"<span style='border-radius:999px; border:1px solid #e2e8f0; padding:0.1rem 0.5rem; font-size:0.75rem; margin-right:0.25rem; background:#f1f5f9;'>{html.escape(t)}</span>"
                        for t in tags_for_doc
                    )
                    st.markdown(chips, unsafe_allow_html=True)

                # Epstein-centric signals and detected LLC entities for this document
                sig = epstein_signals.get(doc_id) if 'epstein_signals' in locals() else None
                if sig:
                    if sig["count"] > 0:
                        st.caption(f"Epstein mentions in document: {sig['count']}")
                    if sig["llcs"]:
                        llc_list = ", ".join(sorted(sig["llcs"]))
                        st.markdown(
                            f"<span style='font-size:0.8rem; color:#334155;'>LLCs detected: {html.escape(llc_list)}</span>",
                            unsafe_allow_html=True,
                        )

                # Entities panel: capitalised names and organisations (simple heuristic + LLCs)
                cur.execute("SELECT content FROM documents WHERE id=?", (doc_id,))
                row = cur.fetchone()
                content_entities = row[0] if row else ""
                people, orgs = extract_entities_for_doc(content_entities, sig)
                if people or orgs:
                    st.markdown("**Entities detected in this document**")
                    if people:
                        st.markdown("*People* (click for analysis):")
                        for idx, person in enumerate(sorted(people)):
                            if st.button(person, key=f"ent_{doc_id}_{idx}"):
                                st.session_state["entity_focus_name"] = person
                    if orgs:
                        st.markdown("*Organisations / companies*:")
                        st.markdown("; ".join(sorted(orgs)))
                else:
                    st.caption("No entities mentioned in this document.")

                # If a person has been selected anywhere, show the corpus-aware summary
                focus_name = st.session_state.get("entity_focus_name")
                if focus_name:
                    st.markdown(f"### Entity: {focus_name}")
                    profile = summarize_entity_person(focus_name)
                    st.markdown(profile)

                # Main text: always show full text in a scrollable pane
                cur.execute("SELECT content FROM documents WHERE id=?", (doc_id,))
                row = cur.fetchone()
                content = row[0] if row else ""
                full_html = highlight_text(content, st.session_state.get("query_input", ""))
                st.markdown(
                    "<div style='max-height:500px; overflow:auto; white-space:pre-wrap; border:1px solid #ddd; padding:8px'>" + full_html + "</div>",
                    unsafe_allow_html=True,
                )

            with doc_col_right:
                if pdf_path:
                    try:
                        with open(pdf_path, "rb") as f:
                            pdf_bytes = f.read()
                        render_pdf_controls(
                            pdf_bytes,
                            pdf_path,
                            doc_id,
                            preview_pages,
                            embed_threshold,
                            content=content,
                            key_suffix=f"_{doc_id}",
                        )
                    except Exception as e:
                        st.error(f"Could not read PDF: {e}")
                else:
                    st.info("No PDF available for this document.")



    # Search and results (semantic over chunks via FAISS + Postgres)
    if query:
        try:
            raw_hits = retrieve_top_k(query, top_k=100)
            # Optional filter by doc_type if selected
            results = []
            for h in raw_hits:
                if selected_types:
                    # We don't have doc_type on the hit; look it up
                    try:
                        cur.execute("SELECT doc_type FROM documents WHERE id = %s", (h["doc_id"],))
                        row = cur.fetchone()
                        doc_type = row[0] if row else None
                    except Exception:
                        doc_type = None
                    if not doc_type or doc_type not in selected_types:
                        continue
                else:
                    doc_type = None

                results.append(
                    {
                        "chunk_id": h["chunk_id"],
                        "doc_id": h["doc_id"],
                        "filename": h["filename"],
                        "chunk_text": h["chunk_text"],
                        "pdf_path": h["pdf_path"],
                        "ai_label": h["ai_label"],
                        "doc_type": doc_type,
                        "score": h["score"],
                        "hybrid_score": h["hybrid_score"],
                        "epstein_count": h["epstein_count"],
                    }
                )

        except Exception as e:
            st.error(f"Search error: {e}")
            results = []

        if not results:
            st.warning("No results found.")
        else:
            # Compute occurrence counts and summaries based on chunk text
            total_mentions = 0
            docs_with_term = 0
            for r in results:
                text = r["chunk_text"] or ""
                cnt = len(list(re.finditer(re.escape(query), text, re.IGNORECASE)))
                r["count"] = cnt
                if cnt > 0:
                    docs_with_term += 1
                    total_mentions += cnt

                r["summary"] = get_summary(text, max_sentences=2)
                r["snippet_html"] = snippet_with_highlight(text, query, radius=400)

            # Header: totals and mode
            total_epstein = sum(r["epstein_count"] for r in results)
            st.markdown(
                f"**Mode:** {search_mode} — **Chunks:** {len(results)} — **Chunks with term:** {docs_with_term} — **Total mentions:** {total_mentions} — **Epstein mentions (all chunks):** {total_epstein}"
            )

            # Display results in a clean list (each result in a bordered card)
            for r in results:
                # Card container start
                st.markdown(
                    "<div class='result-card'>",
                    unsafe_allow_html=True,
                )

                doc_id = r["doc_id"]
                # Prefer AI label as the title when available
                display_title = r.get("ai_label") or Path(r["filename"]).stem
                col1, col2, col3 = st.columns([3, 4, 1])
                with col1:
                    st.subheader(display_title)
                    st.caption(r["filename"])
                    # Show document type if available
                    if r.get("doc_type"):
                        st.caption(f"Type: {r.get('doc_type')}")
                    # Show tags if this document belongs to any frequent tag buckets
                    tags_for_doc = doc_tags.get(doc_id) if 'doc_tags' in locals() else []
                    if tags_for_doc:
                        chips = " ".join(
                            f"<span style='border-radius:999px; border:1px solid #e2e8f0; padding:0.1rem 0.5rem; font-size:0.75rem; margin-right:0.25rem; background:#f1f5f9;'>{html.escape(t)}</span>"
                            for t in tags_for_doc
                        )
                        st.markdown(chips, unsafe_allow_html=True)
                    st.write(r["summary"])
                with col2:
                    st.markdown(
                        f"<div style='white-space:pre-wrap; max-height:200px; overflow:auto; padding:6px'>{r['snippet_html']}</div>",
                        unsafe_allow_html=True,
                    )
                with col3:
                    if r["count"] > 0:
                        st.metric("Mentions", r["count"])
                    # Open this result in the main document viewer (right-hand pane)
                    target_label = filename_to_label.get(Path(r["filename"]).name) if 'filename_to_label' in locals() else None
                    if target_label and st.button("Open document", key=f"open_doc_{doc_id}"):
                        st.session_state["doc_browser"] = target_label

                # Card container end
                st.markdown("</div>", unsafe_allow_html=True)

    conn.close()



def generate_pdf_previews(pdf_bytes: bytes, max_pages: int = 3):
    """Return list of (PIL.Image) for first max_pages pages, or empty list on failure."""
    if convert_from_bytes is None:
        return []
    try:
        images = convert_from_bytes(pdf_bytes, first_page=1, last_page=max_pages)
        return images
    except Exception:
        return []


def get_openai_key():
    """Return OpenAI API key from Streamlit secrets, environment, or a secrets.toml file.

    Checks in order:
    1. `st.secrets["OPENAI_API_KEY"]` if available
    2. `OPENAI_API_KEY` environment variable
    3. `.streamlit/secrets.toml` or `streamlit/secrets.toml` (TOML parsing)
    """
    # 1) try Streamlit secrets
    try:
        if "OPENAI_API_KEY" in st.secrets:
            return st.secrets.get("OPENAI_API_KEY")
    except Exception:
        pass

    # 2) try environment
    key = os.environ.get("OPENAI_API_KEY")
    if key:
        return key

    # 3) try reading secrets TOML files (supports Python 3.11 tomllib or `toml` package)
    toml_paths = [Path(".streamlit/secrets.toml"), Path("streamlit/secrets.toml")]
    toml_content = None
    for p in toml_paths:
        try:
            if p.exists():
                try:
                    import tomllib as _tomllib  # Python 3.11+
                    with p.open("rb") as fh:
                        toml_content = _tomllib.load(fh)
                except Exception:
                    try:
                        import toml as _toml  # fallback library
                        toml_content = _toml.load(str(p))
                    except Exception:
                        toml_content = None
                break
        except Exception:
            continue

    if toml_content and isinstance(toml_content, dict):
        # Support either top-level OPENAI_API_KEY or nested under [secrets]
        if "OPENAI_API_KEY" in toml_content:
            return toml_content.get("OPENAI_API_KEY")
        if toml_content.get("secrets") and "OPENAI_API_KEY" in toml_content.get("secrets"):
            return toml_content.get("secrets").get("OPENAI_API_KEY")

    return None


def call_ai_summary(prompt: str, model: str = "gpt-3.5-turbo") -> str:
    key = get_openai_key()
    if not key:
        raise RuntimeError("OpenAI API key not found. Set OPENAI_API_KEY as an environment variable or in Streamlit secrets.")
    if openai is None:
        raise RuntimeError("openai package not installed. Add 'openai' to requirements.txt and install.")

    # Small, cost-controlled summary prompt
    messages = [
        {"role": "system", "content": "You are a concise summarizer. Return a short (2-3 sentence) summary of the provided document content focusing on the main subject and key details."},
        {"role": "user", "content": prompt}
    ]

    # Support both openai v1 (new) and older (<1.0.0) APIs
    try:
        # New OpenAI client (openai>=1.0.0)
        if hasattr(openai, "OpenAI"):
            client = openai.OpenAI(api_key=key)
            resp = client.chat.completions.create(model=model, messages=messages, temperature=0.2, max_tokens=180)
            try:
                # new-style response access
                return resp.choices[0].message.content.strip()
            except Exception:
                # dict-like fallback
                return resp["choices"][0]["message"]["content"].strip()
        # Fallback for older openai (<1.0.0)
        else:
            openai.api_key = key
            resp = openai.ChatCompletion.create(model=model, messages=messages, temperature=0.2, max_tokens=180)
            return resp["choices"][0]["message"]["content"].strip()
    except Exception as e:
        # Raise a helpful error for the common migration issue
        msg = str(e)
        if "ChatCompletion" in msg and "not supported" in msg:
            raise RuntimeError(
                "OpenAI package uses the new 1.0 interface. Upgrade your code or pin openai==0.28. See https://github.com/openai/openai-python/discussions/742 for migration details."
            ) from e
        raise


def call_ai_entity_analysis(prompt: str, model: str = "gpt-3.5-turbo") -> str:
    """Call the chat model for entity-focused analysis.

    Uses a slightly more detailed system prompt than call_ai_summary and is
    intended for "who is this person" + "how they appear in this corpus" tasks.
    """
    key = get_openai_key()
    if not key:
        raise RuntimeError("OpenAI API key not found. Set OPENAI_API_KEY as an environment variable or in Streamlit secrets.")
    if openai is None:
        raise RuntimeError("openai package not installed. Add 'openai' to requirements.txt and install.")

    messages = [
        {
            "role": "system",
            "content": (
                "You are an investigative analyst helping with research on Jeffrey Epstein and related people. "
                "Given a person name and corpus snippets, you will return a careful markdown analysis following the user's instructions."
            ),
        },
        {"role": "user", "content": prompt},
    ]

    try:
        if hasattr(openai, "OpenAI"):
            client = openai.OpenAI(api_key=key)
            resp = client.chat.completions.create(model=model, messages=messages, temperature=0.1, max_tokens=600)
            try:
                return resp.choices[0].message.content.strip()
            except Exception:
                return resp["choices"][0]["message"]["content"].strip()
        else:
            openai.api_key = key
            resp = openai.ChatCompletion.create(model=model, messages=messages, temperature=0.1, max_tokens=600)
            return resp["choices"][0]["message"]["content"].strip()
    except Exception as e:
        raise


def ai_summary_cached(doc_id: int, content: str) -> str:
    if "ai_summaries" not in st.session_state:
        st.session_state["ai_summaries"] = {}
    cache = st.session_state["ai_summaries"]
    if doc_id in cache:
        return cache[doc_id]
    try:
        with st.spinner("Generating AI summary..."):
            summary = call_ai_summary(content)
            cache[doc_id] = summary
            return summary
    except Exception as e:
        return f"AI summarization failed: {e}"


def ai_label_cached(doc_id: int, content: str, max_words: int = 12) -> str:
    """Return a very short (phrase) label summarizing the document.

    Caches results in session state under `doc_labels`.
    """
    if "doc_labels" not in st.session_state:
        st.session_state["doc_labels"] = {}
    cache = st.session_state["doc_labels"]
    if doc_id in cache:
        return cache[doc_id]

    key = get_openai_key()
    if not key:
        raise RuntimeError("OpenAI API key not found. Set it in Streamlit secrets or environment variable.")

    prompt = (
        f"Provide a single short phrase (no more than {max_words} words) that describes the main topic of the following document. "
        "Be concise and use plain text; do not include punctuation at the ends. \n\nDocument:\n" + (content[:6000] if content else "")
    )

    try:
        with st.spinner("Generating label..."):
            label = call_ai_summary(prompt, model="gpt-3.5-turbo")
            # Normalize label
            label = " ".join(label.strip().split())
            # Truncate to a short phrase if needed
            if len(label.split()) > max_words:
                label = " ".join(label.split()[:max_words]) + "..."

            cache[doc_id] = label
            return label
    except Exception as e:
        # Cache the error string to avoid repeated failures
        cache[doc_id] = f"(label failed)"
        return cache[doc_id]


def highlight_text(text: str, query: str) -> str:
    """Return HTML with occurrences of query terms highlighted using <mark>.
    This implementation avoids nested <mark> tags by inserting sentinel markers
    into the raw text, escaping, then replacing sentinels with <mark> tags.
    """
    if not query:
        return html.escape(text)

    orig = text
    tokens = [t for t in query.split() if t.strip()]
    patterns = []
    if query.strip():
        patterns.append(query.strip())
    patterns += tokens

    # Sort by length descending to match longer phrases first
    patterns = sorted(set(patterns), key=len, reverse=True)

    for pat in patterns:
        try:
            regex = re.compile(re.escape(pat), re.IGNORECASE)
            orig = regex.sub(lambda m: f"%%%HLS_START%%%{m.group(0)}%%%HLS_END%%%", orig)
        except re.error:
            continue

    escaped = html.escape(orig)
    # Replace sentinels with actual mark tags
    escaped = escaped.replace("%%%HLS_START%%%", "<mark>").replace("%%%HLS_END%%%", "</mark>")
    return escaped


def snippet_with_highlight(content: str, query: str, radius: int = 300) -> str:
    """Return a short snippet around the first match with highlights applied."""
    low = content.lower()
    best_idx = None
    for token in (query.split() if query else []):
        idx = low.find(token.lower())
        if idx != -1 and (best_idx is None or idx < best_idx):
            best_idx = idx

    if best_idx is None:
        # No matches: return beginning of content
        snippet = content[:radius]
    else:
        start = max(0, best_idx - radius // 2)
        end = min(len(content), best_idx + radius // 2)
        snippet = ("..." if start > 0 else "") + content[start:end] + ("..." if end < len(content) else "")

    return highlight_text(snippet, query)


def build_plain_snippet_around_query(content: str, query: str, max_chars: int = 1600) -> str:
    """Return a plain-text snippet centred on the first query match, for RAG context.

    If no token from the query is found, fall back to the beginning of the document.
    """
    if not content:
        return ""

    if not query:
        return content[:max_chars]

    low = content.lower()
    best_idx = None
    for token in (query.split() if query else []):
        t = token.strip()
        if not t:
            continue
        idx = low.find(t.lower())
        if idx != -1 and (best_idx is None or idx < best_idx):
            best_idx = idx

    if best_idx is None:
        return content[:max_chars]

    radius = max_chars
    start = max(0, best_idx - radius // 2)
    end = min(len(content), start + radius)
    snippet = content[start:end]
    if start > 0:
        snippet = "..." + snippet
    if end < len(content):
        snippet = snippet + "..."
    return snippet


EPSTEIN_CORE_TERMS = [
    "jeffrey epstein",
    "epstein",
    "ghislaine maxwell",
    "maxwell",
    "little st. james",
    "little saint james",
    "lsj",
]


def extract_epstein_signals(text: str) -> dict:
    """Return basic Epstein-centric signals for a piece of text.

    - count: total matches of core Epstein terms
    - llcs: set of LLC-like entity names (heuristic)
    """
    if not text:
        return {"count": 0, "llcs": set()}

    low = text.lower()
    count = 0
    for term in EPSTEIN_CORE_TERMS:
        count += len(list(re.finditer(re.escape(term), low)))

    # Heuristic LLC extraction: capture uppercase-ish names that end with LLC / L.L.C.
    llc_pattern = re.compile(r"\b([A-Z][A-Za-z0-9& ,.'\-]+?\s+(?:LLC|L\.L\.C\.|L L C))\b")
    llcs = {m.group(1).strip() for m in llc_pattern.finditer(text)}

    return {"count": count, "llcs": llcs}


def extract_entities_for_doc(text: str, eph_sig: dict | None = None) -> tuple[set[str], set[str]]:
    """Heuristic entity extraction for a single document.

    - People: capitalised first+last name pairs.
    - Orgs: LLC-like names plus all-caps multi-word spans that look like organisations.
    """
    people: set[str] = set()
    orgs: set[str] = set()

    if not text:
        return people, orgs

    # Common non-person headings we want to exclude from "People" even if title-cased
    NON_PERSON_HEADWORDS = {
        "agency",
        "case",
        "cases",
        "court",
        "site",
        "armed",
        "associates",
        "information",
        "biographic",
        "birth",
        "city",
        "country",
        "state",
        "booking",
        "system",
        "height",
        "current",
        "date",
        "detention",
        "drug",
        "female",
        "race",
        "fingerprint",
        "health",
        "history",
        "general",
        "identifying",
        "characteristics",
        "documents",
        "immediate",
        "family",
        "incarceration",
        "joint",
        "automated",
        "limited",
        "official",
        "marital",
        "status",
        "mental",
        "competency",
        "numeric",
        "identifiers",
        "offender",
        "originating",
        "perjury",
        "personal",
        "place",
        "received",
        "narrative",
        "separatee",
        "sex",
        "performance",
        "sexual",
        "exploitati",
        "exploitation",
        "special",
        "handling",
        "transport",
        "interst",
        "interstate",
        "updated",
        "package",
        "use",
        "page",
        "vehicle",
        "warrant",
        "numbers",
        "white",
        "ethnicity",
        "negative",
        "media",
        "research",
        "analyst",
        "results",
        "match",
        "hit",
        "other",
        "language",
        "public",
        "records",
        "reviewer",
        "comments",
        "united",
        "states",
        "found",
        "dboi",
        "legal",
        "may",
        "no",
        "not",
        "required",
    }

    # People: conservative "Firstname Lastname" pattern, filtered by stopwords
    people_pattern = re.compile(r"\b([A-Z][a-z]+\s+[A-Z][a-z]+)\b")
    for m in people_pattern.finditer(text):
        name = m.group(1).strip()
        parts = name.split()
        if len(parts) != 2:
            continue
        first, last = parts
        if first.lower() in NON_PERSON_HEADWORDS or last.lower() in NON_PERSON_HEADWORDS:
            continue
        people.add(name)

    # Also catch LAST, FIRST patterns like "MAXWELL, GHISLAINE" as people
    comma_person_pattern = re.compile(r"\b([A-Z][A-Z'\-]+),\s*([A-Z][A-Za-z'\-]+)\b")
    for m in comma_person_pattern.finditer(text):
        last, first = m.group(1), m.group(2)
        full = f"{first.title()} {last.title()}"
        people.add(full)

    # Orgs: reuse LLCs plus simple ALL CAPS sequences
    if eph_sig and eph_sig.get("llcs"):
        orgs.update(eph_sig["llcs"])

    caps_pattern = re.compile(r"\b([A-Z][A-Z0-9,&\-]{2,}(?:\s+[A-Z][A-Z0-9,&\-]{2,})+)\b")
    for m in caps_pattern.finditer(text):
        orgs.add(m.group(1).strip())

    # Post-process orgs: move obvious people forms out, and drop pure headings
    ORG_SUFFIXES = [
        " LLC",
        " L.L.C",
        " INC",
        " CORP",
        " LTD",
        " FOUNDATION",
        " TRUST",
        " COMPANY",
        " LLP",
        " LP ",
        " BANK",
        " RANCH",
        " MANSION",
        " ESTATE",
        " HOLDINGS",
        " PARTNERS",
        " ASSOCIATES",
    ]

    cleaned_orgs: set[str] = set()
    ORG_HEADING_SUFFIXES = {"RESULTS", "CASES", "MATCH", "HIT"}

    for name in orgs:
        # If this looks like LAST, FIRST, treat it as a person instead
        if "," in name:
            m = comma_person_pattern.match(name)
            if m:
                last, first = m.group(1), m.group(2)
                full = f"{first.title()} {last.title()}"
                people.add(full)
                continue

        tokens = name.split()
        # Drop if all tokens are in the non-person heading list
        if tokens and all(t.lower().strip(",;") in NON_PERSON_HEADWORDS for t in tokens):
            continue

        last_tok = tokens[-1].strip(",;") if tokens else ""
        # Drop generic heading-like orgs that end with RESULTS / CASES / MATCH / HIT
        if last_tok.upper() in ORG_HEADING_SUFFIXES:
            continue

        # Also drop short two-token orgs where a token ends with 'results' or 'research'
        if len(tokens) <= 3:
            lowered = [t.lower() for t in tokens]
            if any(t.endswith("results") or t.endswith("research") for t in lowered):
                continue

        # Prefer keeping names with organisation-like suffixes only
        if any(sfx in name for sfx in ORG_SUFFIXES):
            cleaned_orgs.add(name)
            continue

        # Otherwise, drop generic ALL-CAPS spans; they are usually headlines, not entities
        continue

    return people, cleaned_orgs


def _is_globally_known_person(name: str) -> bool:
    """Heuristic check for globally known public figures where we should not
    generate case-specific analysis (Epstein, major politicians, etc.)."""
    n = name.strip().lower()
    if not n:
        return False

    known = {
        "jeffrey epstein",
        "jeffrey edward epstein",
        "epstein, jeffrey",
        "ghislaine maxwell",
        "maxwell, ghislaine",
        "bill clinton",
        "william clinton",
        "donald trump",
        "prince andrew",
        "andrew windsor",
        "alan dershowitz",
        "woody allen",
        "les wexner",
        "leslie wexner",
        "harvey weinstein",
    }

    return n in known


def summarize_entity_person(name: str) -> str:
    """Return a short profile for a person name based on the corpus.

    Produces two sections:
    - "Who this person is" (general description when possible)
    - "My Analysis" (how they appear in and relate to the Epstein documents)
    Results are cached in session_state to avoid repeated calls.
    """
    if "entity_summaries" not in st.session_state:
        st.session_state["entity_summaries"] = {}
    cache = st.session_state["entity_summaries"]
    if name in cache:
        return cache[name]

    # For globally known public figures like Jeffrey Epstein, skip case-specific
    # "My Analysis" and point users to standard research instead.
    if _is_globally_known_person(name):
        summary = (
            f"### Who this person is\n"
            f"{name} is a widely known public figure. For detailed background, consult reliable public sources such as major news organisations or encyclopedias.\n\n"
            "### My Analysis\n"
            "No additional case-specific analysis is generated here because this person is globally known. "
            "Use the RAG assistant and the document viewer to explore how they appear in the Epstein corpus."
        )
        cache[name] = summary
        return summary

    # Gather snippets from documents where this name appears (Postgres only)
    snippets: list[str] = []
    try:
        from core.db import get_connection

        pattern = f"%{name.lower()}%"
        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            "SELECT filename, content FROM documents WHERE LOWER(content) LIKE %s LIMIT 20",
            (pattern,),
        )
        rows = cur.fetchall()
        conn.close()
    except Exception:
        rows = []

    for filename, content in rows:
        snippet = build_plain_snippet_around_query(content or "", name, max_chars=600)
        snippets.append(f"[{filename}]:\n{snippet}")

    if snippets:
        corpus_block = "\n\n".join(snippets)
    else:
        corpus_block = "(No explicit occurrences of this name were found in the corpus.)"

    prompt = (
        f"Person name: {name}\n\n"
        "You are analysing a corpus of documents about Jeffrey Epstein and related people. "
        "Using the document snippets below (which show how this name appears in the Epstein corpus), "
        "write TWO short sections in markdown with the exact headings:\n\n"
        "### Who this person is\n"
        "2-3 sentences describing who this person is, using any general world knowledge you have but staying consistent with the snippets. "
        "If you truly cannot identify the person, say 'Unknown person. I cannot reliably identify who this is.'\n\n"
        "### My Analysis\n"
        "2-3 sentences explaining how this person appears or is connected in these Epstein-related documents (roles, relationships, allegations, or context). "
        "If there is not enough information, say so and give your best guess based only on the snippets. "
        "Treat the snippets as your primary evidence and avoid contradicting them.\n\n"
        "Document snippets:\n" + corpus_block
    )

    try:
        with st.spinner(f"Analysing {name} across the corpus..."):
            summary = call_ai_entity_analysis(prompt, model="gpt-3.5-turbo")
    except Exception as e:
        summary = f"Entity analysis failed: {e}"

    cache[name] = summary
    return summary


def _candidate_tags(ai_label: str | None, doc_type: str | None) -> set[str]:
    """Return a set of candidate semantic tags for a document.

    Tags are derived from:
    - `doc_type` (fine-grained type) and a coarser mapping (e.g., legal, finance, correspondence)
    - The leading words of `ai_label` to capture recurring topics.
    """
    tags: set[str] = set()
    if doc_type:
        norm_type = doc_type.strip().lower()
        if norm_type:
            tags.add(norm_type)

        # Coarse buckets by document type
        coarse_map = {
            "email": ["correspondence"],
            "letter": ["correspondence"],
            "report": ["analysis"],
            "invoice": ["finance"],
            "contract": ["legal"],
            "court": ["legal"],
            "petition": ["legal"],
            "docket": ["legal"],
            "memo": ["internal"],
            "press release": ["media"],
        }

        for t in coarse_map.get(norm_type, []):
            tags.add(t)

    if ai_label:
        txt = ai_label.strip().lower()
        if txt:
            # Strip a leading "email about" prefix if present
            if txt.startswith("email about"):
                txt = txt.replace("email about", "", 1).strip()
            # Use first 1-2 substantive words (>=4 chars) as a loose topic bucket
            tokens = re.findall(r"[a-zA-Z]{4,}", txt)
            if tokens:
                topic = " ".join(tokens[:2])
                tags.add(topic)

    return tags


def compute_doc_tags_for_all(docs: list[tuple]) -> tuple[dict[int, list[str]], set[str]]:
    """Given all documents, compute per-document tags and the set of frequent tags.

    A tag becomes "active" only if it appears on at least 10 documents.
    Returns (doc_id -> [tags], set_of_frequent_tags).
    """
    tag_counts: dict[str, int] = {}
    per_doc_candidates: dict[int, set[str]] = {}

    for doc in docs:
        doc_id, _filename, _pdf_path, ai_label, doc_type = doc
        cands = _candidate_tags(ai_label, doc_type)
        per_doc_candidates[doc_id] = cands
        for t in cands:
            tag_counts[t] = tag_counts.get(t, 0) + 1

    frequent_tags = {t for t, c in tag_counts.items() if c >= 10}
    doc_tags: dict[int, list[str]] = {}
    for doc_id, cands in per_doc_candidates.items():
        active = sorted([t for t in cands if t in frequent_tags])
        if active:
            doc_tags[doc_id] = active

    return doc_tags, frequent_tags


def get_summary(content: str, max_sentences: int = 2) -> str:
    """Simple heuristic summary: return first N sentences or first 300 chars."""
    if not content:
        return ""
    parts = re.split(r'(?<=[.!?])\s+', content.strip())
    sentences = [p.strip() for p in parts if p.strip()]
    if sentences:
        return " ".join(sentences[:max_sentences]) + ("..." if len(sentences) > max_sentences else "")
    return content[:300] + ("..." if len(content) > 300 else "")


def render_pdf_controls(pdf_bytes: bytes, pdf_path: str, doc_id: int, preview_pages: int, embed_threshold: int, content: str | None = None, key_suffix: str = "") -> None:
    """Render PDF metadata, preview, inline view, download, and AI summary controls.

    - `key_suffix` helps keep widget keys unique when used in multiple places.
    - `content` is optional and used by the AI summary button.
    """
    size = len(pdf_bytes)
    page_count = None
    if PdfReader is not None:
        try:
            reader = PdfReader(io.BytesIO(pdf_bytes))
            page_count = len(reader.pages)
        except Exception:
            page_count = None

    st.markdown(f"**Size:** {size/1024:.1f} KB  \n**Pages:** {page_count if page_count is not None else 'unknown'}")

    # Inline preview: show first N pages as images to avoid new-tab blocking
    if st.button("Preview pages", key=f"preview_{doc_id}{key_suffix}"):
        imgs = generate_pdf_previews(pdf_bytes, max_pages=preview_pages)
        if imgs:
            for i, img in enumerate(imgs, start=1):
                buf = BytesIO()
                img.save(buf, format="PNG")
                buf.seek(0)
                st.image(buf, caption=f"Page {i}", use_column_width=True)
        else:
            st.error("Could not generate preview images. Ensure `pdf2image` and poppler are available on the server.")

    # Inline embed for small PDFs (always render directly in the right-hand pane)
    if size <= embed_threshold:
        base64_pdf = base64.b64encode(pdf_bytes).decode("utf-8")
        pdf_display = f'''<object data="data:application/pdf;base64,{base64_pdf}" type="application/pdf" width="100%" height="800px"><p>PDF viewer is not available. Use the preview or download the PDF.</p></object>'''
        st.markdown(pdf_display, unsafe_allow_html=True)
    else:
        st.info("PDF is large; use Preview pages or Download PDF.")

    st.download_button(
        "Download PDF",
        data=pdf_bytes,
        file_name=Path(pdf_path).name,
        mime="application/pdf",
        key=f"dl_{doc_id}{key_suffix}",
    )

    # AI summary (optional)
    if content is not None and st.button("AI summary", key=f"ai_doc_{doc_id}{key_suffix}"):
        key = get_openai_key()
        if not key:
            st.error("OpenAI API key not found. Do NOT paste your key into the chat. Set it as the environment variable OPENAI_API_KEY or in Streamlit secrets.")
        else:
            summary = ai_summary_cached(doc_id, content)
            st.markdown(f"**AI summary:**\n\n{summary}")


# ---------------------- FAISS RAG helpers ----------------------

def load_vector_index(index_path: str = 'vectors.index', map_path: str = 'vector_map.json'):
    """Load a FAISS index and the id mapping (index position -> chunk id).

    The mapping is produced by scripts/rebuild_faiss.py, which streams
    embeddings from the `chunks` table and stores the corresponding
    chunk IDs in vector_map.json.
    """
    from pathlib import Path
    import json

    p_idx = Path(index_path)
    p_map = Path(map_path)
    if not p_idx.exists() or not p_map.exists():
        raise RuntimeError('Vector index or mapping not found. Run `python scripts/build_embeddings.py` first.')

    try:
        import faiss
    except Exception:
        raise RuntimeError('faiss not installed. Add faiss-cpu to requirements and install.')

    index = faiss.read_index(str(p_idx))
    mapping = json.loads(p_map.read_text())
    ids = mapping.get('ids', [])
    return index, ids


def embed_text(text: str, model: str = 'text-embedding-3-small', local_model_name: str = 'all-MiniLM-L6-v2') -> list:
    """Return embedding vector for a single piece of text. Prefers local sentence-transformers if enabled via env var USE_LOCAL_EMBEDDINGS=1 or available.

    Falls back to OpenAI embeddings if local is not requested/available.
    """
    use_local = os.environ.get('USE_LOCAL_EMBEDDINGS') == '1'

    # Try local model first if requested
    if use_local:
        try:
            from sentence_transformers import SentenceTransformer
            model_local = SentenceTransformer(local_model_name)
            emb = model_local.encode([text], convert_to_numpy=True, normalize_embeddings=True)
            return emb[0].tolist()
        except Exception as e:
            raise RuntimeError(f'Local embeddings requested but failed to load or compute: {e}')

    # Otherwise use OpenAI embeddings
    key = get_openai_key()
    if not key:
        raise RuntimeError('OpenAI API key not found and local embeddings not enabled. Set USE_LOCAL_EMBEDDINGS=1 to use a local model, or set OPENAI_API_KEY.')
    try:
        import openai
    except Exception:
        raise RuntimeError('openai package not installed. Add it to requirements.txt')

    try:
        if hasattr(openai, 'OpenAI'):
            client = openai.OpenAI(api_key=key)
            resp = client.embeddings.create(model=model, input=[text])
            return resp.data[0].embedding
        else:
            openai.api_key = key
            resp = openai.Embedding.create(model=model, input=[text])
            return resp['data'][0]['embedding']
    except Exception as e:
        raise


    chunk_ids = []
def retrieve_top_k(query: str, top_k: int = 5, index_path: str = 'vectors.index', map_path: str = 'vector_map.json', emb_model: str = 'text-embedding-3-small') -> list:
    """Return top-k chunk-level hits from FAISS, joined to documents.

    Each result is a dict with keys:
    - chunk_id, doc_id, filename, chunk_text, pdf_path, ai_label,
      score, hybrid_score, epstein_count.

    Retrieval flow:
    - embed the query
    - search FAISS index
    - map vector positions -> chunk IDs via vector_map.json
    - fetch chunk + document metadata from Postgres
    - apply a light hybrid re-ranking using lexical matches and
      Epstein-centric signals.
    """
    import numpy as np

    index, id_list = load_vector_index(index_path=index_path, map_path=map_path)
    q_emb = embed_text(query, model=emb_model)
    xb = np.array([q_emb], dtype='float32')
    import faiss
    faiss.normalize_L2(xb)
    # Retrieve a slightly larger pool first for hybrid re-ranking
    pool_k = max(top_k * 3, top_k + 5)
    D, I = index.search(xb, pool_k)
    idxs = I[0].tolist()
    scores = D[0].tolist()

    # Collect chunk IDs corresponding to FAISS positions
    scores_map: dict[int, float] = {}
    for pos, score in zip(idxs, scores):
        if pos < 0 or pos >= len(id_list):
            continue
        chunk_id = id_list[pos]
        # Keep best (highest) score per chunk_id
        if chunk_id not in scores_map or score > scores_map[chunk_id]:
            scores_map[chunk_id] = float(score)

    if not scores_map:
        return []

    # Fetch chunk + document metadata from Postgres in a single query
    try:
        from core.db import get_connection

        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            """
            SELECT c.id, c.doc_id, c.text, d.filename, d.pdf_path, d.ai_label
            FROM chunks c
            JOIN documents d ON c.doc_id = d.id
            WHERE c.id = ANY(%s)
            """,
            (list(scores_map.keys()),),
        )
        rows = cur.fetchall()
        conn.close()
    except Exception:
        rows = []

    # Hybrid re-ranking: prefer chunks that both score well in FAISS and have
    # strong lexical and Epstein signals.
    re_ranked = []
    for row in rows:
        chunk_id, doc_id, chunk_text, filename, pdf_path, ai_label = row
        base = scores_map.get(chunk_id, 0.0)
        text = chunk_text or ""
        # Lexical overlap with query
        lex = 0
        if query:
            try:
                lex = len(list(re.finditer(re.escape(query), text, re.IGNORECASE)))
            except re.error:
                lex = 0
        # Epstein signals
        sig = extract_epstein_signals(text)
        ep_count = sig["count"]
        # Simple linear combination: FAISS score plus bonuses
        hybrid = base + 0.05 * lex + 0.02 * ep_count
        re_ranked.append(
            {
                "chunk_id": chunk_id,
                "doc_id": doc_id,
                "chunk_text": text,
                "filename": filename,
                "pdf_path": pdf_path,
                "ai_label": ai_label,
                "score": float(base),
                "hybrid_score": float(hybrid),
                "epstein_count": ep_count,
            }
        )

    re_ranked.sort(key=lambda x: x["hybrid_score"], reverse=True)
    return re_ranked[:top_k]


def rag_answer(query: str, top_k: int = 5, emb_model: str = 'text-embedding-3-small', qa_model: str = 'gpt-3.5-turbo') -> tuple:
    """Perform retrieval over chunks, then ask the LLM to answer.

    Returns (answer_text, [source_filenames]).
    """
    hits = retrieve_top_k(query, top_k=top_k, emb_model=emb_model)
    if not hits:
        return 'No relevant documents found to answer your question.', []

    # Build context: include focused snippets around the query terms so the model
    # sees the exact regions where entities (like LLCs or people) are mentioned.
    contexts = []
    sources = []
    for h in hits:
        snippet = build_plain_snippet_around_query(h["chunk_text"] or "", query, max_chars=2000)
        contexts.append(f"### {h['filename']}\n{snippet}")
        sources.append(h["filename"])

    system = (
        "You are an investigative research assistant specialising in Jeffrey Epstein, his associates, "
        "their companies (LLCs, trusts, foundations), and related legal and financial matters. "
        "You are given a user question and a set of document excerpts (each tagged with a filename). "
        "Carefully and slowly read EVERY line of ALL excerpts provided before answering.\n\n"
        "Instructions you MUST follow:\n"
        "1) Directly answer the user's question in clear, precise language, grounding every claim in the text.\n"
        "2) Pay extremely close attention to all proper names, company names (especially any LLCs), entities, and dates.\n"
        "   If the user mentions a specific person, entity, or LLC, search ALL excerpts carefully for that exact name and very close variants.\n"
        "3) If the question is about whether something occurs (e.g., mentions of a topic, LLC, or person), "
        "   explicitly state whether it appears in the excerpts, and if so, summarise ALL relevant passages, not just one.\n"
        "4) If you do not see the requested entity or fact in the excerpts, say that it does not appear in the provided text, "
        "   but avoid speculating beyond what is present.\n"
        "5) At the end, include a SOURCES line listing all filenames you relied on."
    )

    user = (
        "User question:\n" + query + "\n\n" +
        "Document excerpts (each section starts with its filename):\n\n" +
        "\n\n---\n\n".join(contexts) +
        "\n\nRespond following the instructions."
    )

    # Call chat model
    key = get_openai_key()
    if not key:
        raise RuntimeError('OpenAI API key not configured')

    try:
        import openai
        if hasattr(openai, 'OpenAI'):
            client = openai.OpenAI(api_key=key)
            resp = client.chat.completions.create(model=qa_model, messages=[{'role':'system','content':system},{'role':'user','content':user}], temperature=0.0, max_tokens=800)
            ans = ''
            try:
                ans = resp.choices[0].message.content.strip()
            except Exception:
                ans = resp['choices'][0]['message']['content'].strip()
        else:
            openai.api_key = key
            resp = openai.ChatCompletion.create(model=qa_model, messages=[{'role':'system','content':system},{'role':'user','content':user}], temperature=0.0, max_tokens=800)
            ans = resp['choices'][0]['message']['content'].strip()
    except Exception as e:
        raise

    # Attempt to extract SOURCES line, while also removing it from the displayed answer
    found_sources = []
    try:
        cleaned_lines = []
        for line in ans.splitlines():
            upper = line.strip().upper()
            if upper.startswith('SOURCES') or upper.startswith('SOURCE'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    items = [p.strip().strip('`"') for p in parts[1].split(',') if p.strip()]
                    found_sources = items
                # Skip adding this line so the UI does not show a comma-separated SOURCES line
                continue
            cleaned_lines.append(line)
        ans = "\n".join(cleaned_lines)
    except Exception:
        found_sources = []

    if not found_sources:
        found_sources = sources[:min(len(sources), top_k)]

    return ans, found_sources

if __name__ == "__main__":
    main()