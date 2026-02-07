import os
import sqlite3
from pathlib import Path
from workers import tasks


def test_scan_nested_pdfs(tmp_path):
    # Setup nested structure: DataSet 10/VOL1/IMAGES/sub/file.PDF (uppercase IMAGES and .PDF)
    base = tmp_path / 'data' / 'raw' / 'DataSet 10' / 'VOL1' / 'IMAGES' / 'sub'
    base.mkdir(parents=True)
    (base / 'DOC1.PDF').write_text('PDF-DUMMY-1')
    (base / 'doc2.pdf').write_text('PDF-DUMMY-2')
    (base / 'ignore.txt').write_text('should be ignored')

    # Use a temporary DB
    tmp_db = tmp_path / 'database.db'
    tasks.DB_PATH = tmp_db
    os.environ.pop('DATABASE_URL', None)

    # Run scan for PDFs only
    tasks.scan_and_populate(str(tmp_path / 'data' / 'raw' / 'DataSet 10'), batch_size=1, exts=['.pdf'])

    conn = sqlite3.connect(tmp_db)
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM processed_files")
    count = cur.fetchone()[0]
    cur.execute("SELECT path FROM processed_files ORDER BY path")
    rows = [r[0] for r in cur.fetchall()]
    conn.close()

    assert count == 2
    # ensure paths list contains our PDFs and path contains 'DataSet 10' with space
    assert any('DOC1.PDF' in p for p in rows)
    assert any('doc2.pdf' in p for p in rows)
    assert 'DataSet 10' in rows[0]
