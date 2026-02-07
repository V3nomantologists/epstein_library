import sqlite3
import sys
from pathlib import Path
# Make script runnable directly (allow `from config.settings import ...` when executed)
sys.path.append(str(Path(__file__).resolve().parents[1]))
from config.settings import PARSED_DIR, RAW_DIR, DB_PATH


def ensure_pdf_path_and_fts(conn):
    """Ensure the `documents` table has `pdf_path` and `ai_label` columns and the `docs_fts` virtual table exists and is populated."""
    cur = conn.cursor()

    # Check documents table columns
    cur.execute("PRAGMA table_info(documents)")
    cols = [row[1] for row in cur.fetchall()]

    if "pdf_path" not in cols:
        print("Adding missing column `pdf_path` to `documents` table...")
        cur.execute("ALTER TABLE documents ADD COLUMN pdf_path TEXT")

        # Populate pdf_path for existing rows based on filename
        cur.execute("SELECT id, filename FROM documents")
        for doc_id, filename in cur.fetchall():
            pdf_name = Path(filename).stem + ".pdf"
            pdf_full_path = None
            # Prefer the dataset10 raw folder if it exists (large datasets are stored here)
            raw_search_paths = []
            try:
                from config.settings import RAW_DATASET_DIR
                if RAW_DATASET_DIR.exists():
                    raw_search_paths.append(RAW_DATASET_DIR)
            except Exception:
                pass
            raw_search_paths.append(RAW_DIR)

            for raw_search_root in raw_search_paths:
                for pdf in raw_search_root.rglob(pdf_name):
                    pdf_full_path = str(pdf)
                    break
                if pdf_full_path:
                    break

            if pdf_full_path:
                cur.execute("UPDATE documents SET pdf_path = ? WHERE id = ?", (pdf_full_path, doc_id))
        conn.commit()
        print("`pdf_path` column added and populated.")
    else:
        print("`pdf_path` column already present.")

    # Add ai_label column for persistent, pre-generated AI labels
    if "ai_label" not in cols:
        print("Adding missing column `ai_label` to `documents` table...")
        cur.execute("ALTER TABLE documents ADD COLUMN ai_label TEXT")
        conn.commit()
        print("`ai_label` column added (empty).")
    else:
        print("`ai_label` column already present.")

    # Add doc_type and type_source columns to categorize documents
    if "doc_type" not in cols:
        print("Adding missing column `doc_type` to `documents` table...")
        cur.execute("ALTER TABLE documents ADD COLUMN doc_type TEXT")
        conn.commit()
        print("`doc_type` column added (empty).")
    else:
        print("`doc_type` column already present.")

    if "type_source" not in cols:
        print("Adding missing column `type_source` to `documents` table...")
        cur.execute("ALTER TABLE documents ADD COLUMN type_source TEXT")
        conn.commit()
        print("`type_source` column added (empty).")
    else:
        print("`type_source` column already present.")

    # Ensure docs_fts exists
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='docs_fts'")
    if not cur.fetchone():
        print("Creating missing `docs_fts` FTS5 virtual table...")
        cur.execute("CREATE VIRTUAL TABLE docs_fts USING fts5(filename, content);")

        # Populate the FTS table
        cur.execute("SELECT id, filename, content FROM documents")
        rows = cur.fetchall()
        for doc_id, filename, content in rows:
            cur.execute("INSERT INTO docs_fts (rowid, filename, content) VALUES (?, ?, ?)", (doc_id, filename, content))
        conn.commit()
        print("`docs_fts` created and populated.")
    else:
        # If it exists but empty, populate it
        cur.execute("SELECT count(*) FROM docs_fts")
        count = cur.fetchone()[0]
        if count == 0:
            print("Populating existing empty `docs_fts` table...")
            cur.execute("SELECT id, filename, content FROM documents")
            for doc_id, filename, content in cur.fetchall():
                cur.execute("INSERT INTO docs_fts (rowid, filename, content) VALUES (?, ?, ?)", (doc_id, filename, content))
            conn.commit()
            print("`docs_fts` populated.")
        else:
            print("`docs_fts` already exists and is populated.")


def main():
    # If DB doesn't exist, build it from scratch
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='documents'")
    if not cur.fetchone():
        # Create tables
        print("Creating `documents` and `docs_fts` tables...")
        cur.execute(
            "CREATE TABLE documents(\n        id INTEGER PRIMARY KEY,\n        filename TEXT,\n        content TEXT,\n        pdf_path TEXT,\n        ai_label TEXT\n    )"
        )
        cur.execute("CREATE VIRTUAL TABLE docs_fts USING fts5(filename, content);")

        # Process text files
        for txt_file in PARSED_DIR.glob("*.txt"):
            with open(txt_file, "r", encoding="utf-8") as f:
                text = f.read()

            pdf_name = txt_file.stem + ".pdf"
            pdf_full_path = None

            for pdf in RAW_DIR.rglob(pdf_name):
                pdf_full_path = str(pdf)
                break

            cur.execute(
                "INSERT INTO documents (filename, content, pdf_path, ai_label) VALUES (?, ?, ?, ?)",
                (txt_file.name, text, pdf_full_path, None)
            )

            doc_id = cur.lastrowid

            cur.execute(
                "INSERT INTO docs_fts (rowid, filename, content) VALUES (?, ?, ?)",
                (doc_id, txt_file.name, text)
            )

        conn.commit()
        print("Database built successfully with `pdf_path` and `ai_label` columns.")

    else:
        # Existing DB: attempt migration (add column, populate, ensure FTS)
        ensure_pdf_path_and_fts(conn)

    conn.close()


if __name__ == "__main__":
    main()
