"""Sync `chunks` table into an FTS5 virtual table `chunks_fts`.

Usage:
  python scripts/sync_fts.py

This is idempotent: it will create the virtual table and populate missing rows.
"""
import sqlite3
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).resolve().parents[1]))
from config.settings import DB_PATH


def ensure_fts(conn: sqlite3.Connection):
    cur = conn.cursor()
    # Drop and recreate the FTS table to avoid corruption issues and ensure a fresh rebuild
    try:
        cur.execute('DROP TABLE IF EXISTS chunks_fts')
    except Exception:
        # ignore failures to drop
        pass
    cur.execute("CREATE VIRTUAL TABLE chunks_fts USING fts5(text, content='chunks', content_rowid='id')")
    conn.commit()

    # Populate the FTS table from chunks
    cur.execute('SELECT id, text FROM chunks')
    rows = cur.fetchall()
    for r in rows:
        cur.execute('INSERT INTO chunks_fts(rowid, text) VALUES (?, ?)', (r[0], r[1] or ''))
    conn.commit()
    print(f'Populated chunks_fts with {len(rows)} rows')


if __name__ == '__main__':
    conn = sqlite3.connect(DB_PATH)
    ensure_fts(conn)
    conn.close()
