"""
System validation checklist for end-to-end pipeline health.
Verifies DB, queues, workers, ingestion, OCR, and search.
"""
import os
import sys
import time
import psycopg2
import redis
from rq import Queue
from pathlib import Path

DB_URL = os.environ.get('DATABASE_URL')
REDIS_URL = os.environ.get('REDIS_URL', 'redis://localhost:6379/0')


def check_db():
    print("[CHECK] DB connectivity...")
    try:
        conn = psycopg2.connect(DB_URL)
        cur = conn.cursor()
        cur.execute("SELECT 1")
        cur.close()
        conn.close()
        print("[OK] DB connection succeeded.")
        return True
    except Exception as e:
        print(f"[FAIL] DB connection: {e}")
        return False

def check_redis():
    print("[CHECK] Redis connectivity...")
    try:
        r = redis.from_url(REDIS_URL)
        r.ping()
        print("[OK] Redis connection succeeded.")
        return True
    except Exception as e:
        print(f"[FAIL] Redis connection: {e}")
        return False

def check_queue():
    print("[CHECK] RQ queue health...")
    try:
        q = Queue(connection=redis.from_url(REDIS_URL))
        q_ocr = Queue('ocr', connection=redis.from_url(REDIS_URL))
        print(f"[OK] Queues: default({len(q)}) ocr({len(q_ocr)})")
        return True
    except Exception as e:
        print(f"[FAIL] Queue: {e}")
        return False

def check_worker_claim():
    print("[CHECK] Worker can claim rows...")
    try:
        conn = psycopg2.connect(DB_URL)
        cur = conn.cursor()
        cur.execute("SELECT path FROM processed_files WHERE status='pending' LIMIT 1")
        row = cur.fetchone()
        cur.close()
        conn.close()
        if row:
            print(f"[OK] Found pending row: {row[0]}")
            return True
        else:
            print("[WARN] No pending rows to claim.")
            return False
    except Exception as e:
        print(f"[FAIL] Worker claim: {e}")
        return False

def check_ingest_sample():
    print("[CHECK] At least 1 document fully ingested...")
    try:
        conn = psycopg2.connect(DB_URL)
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM processed_files WHERE status='done'")
        count = cur.fetchone()[0]
        cur.close()
        conn.close()
        if count > 0:
            print(f"[OK] {count} documents ingested.")
            return True
        else:
            print("[FAIL] No documents ingested.")
            return False
    except Exception as e:
        print(f"[FAIL] Ingest check: {e}")
        return False

def check_ocr_sample():
    print("[CHECK] OCR works on at least 1 sample...")
    try:
        conn = psycopg2.connect(DB_URL)
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM processed_files WHERE status='done' AND pages_ocrd > 0")
        count = cur.fetchone()[0]
        cur.close()
        conn.close()
        if count > 0:
            print(f"[OK] {count} documents OCR'd.")
            return True
        else:
            print("[WARN] No OCR'd documents found.")
            return False
    except Exception as e:
        print(f"[FAIL] OCR check: {e}")
        return False

def check_search():
    print("[CHECK] Search returns results...")
    try:
        from scripts.hybrid_search import search
        results = search("test")
        if results:
            print(f"[OK] Search returned {len(results)} results.")
            return True
        else:
            print("[FAIL] Search returned no results.")
            return False
    except Exception as e:
        print(f"[FAIL] Search: {e}")
        return False

def main():
    print("==== SYSTEM VALIDATION CHECKLIST ====")
    all_ok = True
    all_ok &= check_db()
    all_ok &= check_redis()
    all_ok &= check_queue()
    all_ok &= check_worker_claim()
    all_ok &= check_ingest_sample()
    all_ok &= check_ocr_sample()
    all_ok &= check_search()
    if all_ok:
        print("\n[SUCCESS] All system checks passed!")
    else:
        print("\n[FAIL] One or more checks failed. See above.")

if __name__ == "__main__":
    main()
