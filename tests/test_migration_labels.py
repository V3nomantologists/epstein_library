import sys
from pathlib import Path
# allow tests to import project modules
sys.path.append(str(Path(__file__).resolve().parents[1]))

import sqlite3
from scripts.build_database import ensure_pdf_path_and_fts
from config.settings import DB_PATH


def test_ai_label_column_exists():
    conn = sqlite3.connect(DB_PATH)
    ensure_pdf_path_and_fts(conn)
    cur = conn.cursor()
    cur.execute("PRAGMA table_info(documents)")
    cols = [r[1] for r in cur.fetchall()]
    conn.close()
    assert "ai_label" in cols, "ai_label column should exist after migration"
    assert "doc_type" in cols, "doc_type column should exist after migration"
    assert "type_source" in cols, "type_source column should exist after migration"
