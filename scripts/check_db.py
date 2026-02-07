import sys
from pathlib import Path
sys.path.append(str(Path(__file__).resolve().parents[1]))
from config.settings import DB_PATH
import sqlite3
conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()
print('PRAGMA integrity_check =>', cur.execute('PRAGMA integrity_check').fetchall())
print('Tables =>', cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall())
conn.close()