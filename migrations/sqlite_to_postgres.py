"""One-time migration helper to copy SQLite documents to Postgres.

Usage: set DATABASE_URL env var to target Postgres and run:
  python migrations/sqlite_to_postgres.py
"""
import os
import sqlite3
from psycopg2.extras import execute_values
import psycopg2
import sys
from pathlib import Path
# Make script runnable directly (allow `from config.settings import ...` when executed)
sys.path.append(str(Path(__file__).resolve().parents[1]))
from config.settings import DB_PATH


def migrate():
    database_url = os.environ.get('DATABASE_URL')
    if not database_url:
        print('Please set DATABASE_URL to your Postgres instance (e.g. postgresql://user:pw@host/db)')
        return
    src = sqlite3.connect(DB_PATH)
    cur_src = src.cursor()
    cur_src.execute('SELECT id, filename, content, pdf_path, ai_label, doc_type, type_source FROM documents')
    rows = cur_src.fetchall()
    print(f"Found {len(rows)} rows in SQLite DB")

    dst = psycopg2.connect(database_url)
    cur_dst = dst.cursor()
    # Ensure table exists -- create a minimal documents table if not present
    cur_dst.execute("""
    CREATE TABLE IF NOT EXISTS documents (
        id SERIAL PRIMARY KEY,
        filename TEXT UNIQUE,
        content TEXT,
        pdf_path TEXT,
        ai_label TEXT,
        doc_type TEXT,
        type_source TEXT
    )
    """)
    dst.commit()

    to_insert = []
    for r in rows:
        to_insert.append((r[1], r[2], r[3], r[4], r[5], r[6]))
    execute_values(cur_dst, "INSERT INTO documents (filename, content, pdf_path, ai_label, doc_type, type_source) VALUES %s ON CONFLICT (filename) DO NOTHING", to_insert)
    dst.commit()
    dst.close()
    src.close()
    print('Migration complete')


if __name__ == '__main__':
    migrate()
