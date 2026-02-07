"""Quick script to inspect processed_files counts (Postgres or SQLite)."""
import sys
from pathlib import Path
# Ensure project root is on sys.path so local modules can be imported
sys.path.append(str(Path(__file__).resolve().parents[1]))
import os
import sqlite3
import psycopg2

if __name__ == '__main__':
    database_url = os.environ.get('DATABASE_URL')
    if database_url:
        conn = psycopg2.connect(database_url)
        cur = conn.cursor()
        cur.execute("SELECT status, COUNT(*) FROM processed_files GROUP BY status")
        for r in cur.fetchall():
            print(r[0], r[1])
        cur.close()
        conn.close()
    else:
        conn = sqlite3.connect('data/database.db')
        cur = conn.cursor()
        try:
            cur.execute('SELECT status, COUNT(*) FROM processed_files GROUP BY status')
            for r in cur.fetchall():
                print(r[0], r[1])
        except Exception as e:
            print('No processed_files table or error:', e)
        cur.close()
        conn.close()
