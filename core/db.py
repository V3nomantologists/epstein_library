"""Shared Postgres connection helpers.

This module centralises access to the Postgres database defined by
DATABASE_URL. The new ingestion and search stack uses Postgres as the
single source of truth.
"""
import os
from contextlib import contextmanager

import psycopg2


def get_database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set; Postgres backend is required.")
    return url


def get_connection():
    """Return a new psycopg2 connection to Postgres.

    Callers are responsible for closing the connection when finished.
    """
    url = get_database_url()
    return psycopg2.connect(url)


@contextmanager
def get_cursor():
    """Context manager yielding a cursor and handling commit/close.

    Example::

        with get_cursor() as (cur, conn):
            cur.execute("SELECT 1")
    """
    conn = get_connection()
    try:
        cur = conn.cursor()
        yield cur, conn
        conn.commit()
    finally:
        try:
            cur.close()
        except Exception:
            pass
        conn.close()
