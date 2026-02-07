"""Bulk ingestion helper for large datasets.

Usage examples:
  python ingest/bulk_ingest.py --path data/raw/dataset10 --batch-size 1000

This script is safe to re-run and inserts text files into the DB in batches.
"""
import argparse
from pathlib import Path
import os
import sqlite3
from psycopg2.extras import execute_values
import psycopg2
from config.settings import DB_PATH, RAW_DATASET_DIR


def connect_postgres():
    database_url = os.environ.get('DATABASE_URL')
    if database_url:
        return psycopg2.connect(database_url)
    return None


def ingest(path, batch_size=1000):
    p = Path(path)
    if not p.exists():
        print(f"Path does not exist: {p}")
        return
    files = list(p.rglob('*.txt'))
    print(f"Found {len(files)} files to ingest")

    conn_pg = connect_postgres()
    if conn_pg:
        cur = conn_pg.cursor()
        to_insert = []
        for f in files:
            with open(f, 'r', encoding='utf-8', errors='ignore') as fh:
                text = fh.read()
            cur.execute("SELECT id FROM documents WHERE filename=%s", (f.name,))
            if cur.fetchone():
                continue
            to_insert.append((f.name, text, None, None))
            if len(to_insert) >= batch_size:
                execute_values(cur, "INSERT INTO documents (filename, content, pdf_path, ai_label) VALUES %s", to_insert)
                conn_pg.commit()
                print(f"Inserted {len(to_insert)} records")
                to_insert = []
        if to_insert:
            execute_values(cur, "INSERT INTO documents (filename, content, pdf_path, ai_label) VALUES %s", to_insert)
            conn_pg.commit()
        conn_pg.close()
    else:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        for i, f in enumerate(files, 1):
            with open(f, 'r', encoding='utf-8', errors='ignore') as fh:
                text = fh.read()
            cur.execute("SELECT id FROM documents WHERE filename=?", (f.name,))
            if cur.fetchone():
                continue
            cur.execute("INSERT INTO documents (filename, content, pdf_path, ai_label) VALUES (?, ?, ?, ?)", (f.name, text, None, None))
            if i % batch_size == 0:
                conn.commit()
                print(f"Inserted {i} files")
        conn.commit()
        conn.close()

    print("Bulk ingest complete")


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--path', default=str(RAW_DATASET_DIR if RAW_DATASET_DIR.exists() else Path('data/raw/DataSet10')), help='Directory of text files to ingest')
    parser.add_argument('--batch-size', type=int, default=1000)
    args = parser.parse_args()
    ingest(args.path, args.batch_size)
