import psycopg2
conn = psycopg2.connect("postgresql://epstein:epstein@localhost:5433/epstein")
cur = conn.cursor()
cur.execute('''
CREATE TABLE IF NOT EXISTS chunks (
    id SERIAL PRIMARY KEY,
    doc_id INTEGER,
    filename TEXT,
    chunk_index INTEGER,
    text TEXT,
    token_count INTEGER,
    checksum TEXT UNIQUE,
    created_at TIMESTAMP,
    embedding FLOAT[]
);
''')
conn.commit()
print("[INFO] chunks table created (if not already present)")
cur.close()
conn.close()