import os
import sqlite3
import tempfile
from pathlib import Path
import shutil

from workers import tasks


def test_scan_and_populate_sqlite(tmp_path):
    # prepare temp dir with small text files
    src = tmp_path / 'raw' / 'DataSet10'
    src.mkdir(parents=True)
    (src / 'a.txt').write_text('hello world')
    (src / 'sub').mkdir()
    (src / 'sub' / 'b.txt').write_text('another')

    # point DB_PATH to a temp DB inside tmp_path
    tmp_db = tmp_path / 'database.db'
    tasks.DB_PATH = tmp_db

    # ensure DATABASE_URL not set to force SQLite path
    os.environ.pop('DATABASE_URL', None)

    # run scan
    tasks.scan_and_populate(str(src), batch_size=1)

    # verify processed_files rows exist
    conn = sqlite3.connect(tmp_db)
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM processed_files")
    count = cur.fetchone()[0]
    conn.close()
    assert count == 2
