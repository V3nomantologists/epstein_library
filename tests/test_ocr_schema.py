import sqlite3
import os
from pathlib import Path
from workers import tasks


def test_processed_table_has_ocr_columns(tmp_path):
    # use temp db
    tmp_db = tmp_path / 'database.db'
    tasks.DB_PATH = tmp_db
    os.environ.pop('DATABASE_URL', None)

    # run scan to create the table
    p = tmp_path / 'raw'
    p.mkdir()
    (p / 'a.txt').write_text('hello')

    tasks.scan_and_populate(str(p), batch_size=1)

    conn = sqlite3.connect(tmp_db)
    cur = conn.cursor()
    cur.execute("PRAGMA table_info(processed_files)")
    cols = [r[1] for r in cur.fetchall()]
    conn.close()

    assert 'ocr_attempts' in cols
    assert 'pages_extracted' in cols
    assert 'pages_ocrd' in cols
