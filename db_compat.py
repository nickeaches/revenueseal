from __future__ import annotations

import os
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
USE_POSTGRES = DATABASE_URL.startswith("postgresql://") or DATABASE_URL.startswith("postgres://")


def _pg_sql(query: str) -> str:
    q = query.strip()
    # Psycopg uses %s placeholders. Escape existing literal percent signs first.
    q = q.replace("%", "%%").replace("?", "%s")
    if re.match(r"(?is)^INSERT\s+OR\s+IGNORE\s+INTO\s+", q):
        q = re.sub(r"(?is)^INSERT\s+OR\s+IGNORE\s+", "INSERT ", q, count=1)
        q = q.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
    return q


class PgCursorCompat:
    def __init__(self, cursor, lastrowid=None):
        self._cursor = cursor
        self.lastrowid = lastrowid

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()


class PgConnCompat:
    def __init__(self, conn):
        self._conn = conn

    def execute(self, query: str, params=()):
        from psycopg.rows import dict_row

        q = _pg_sql(query)
        wants_id = bool(re.match(r"(?is)^\s*INSERT\s+INTO\s+(leads|tasks)\b", q)) and "RETURNING" not in q.upper()
        if wants_id:
            q = q.rstrip().rstrip(";") + " RETURNING id"
        cur = self._conn.cursor(row_factory=dict_row)
        cur.execute(q, tuple(params or ()))
        lastrowid = None
        if wants_id:
            row = cur.fetchone()
            if row:
                lastrowid = row["id"]
        return PgCursorCompat(cur, lastrowid=lastrowid)

    def executescript(self, script: str):
        cur = self._conn.cursor()
        cur.execute(script)
        return PgCursorCompat(cur)


@contextmanager
def open_db(sqlite_path: Path):
    if USE_POSTGRES:
        import psycopg
        from psycopg.rows import dict_row

        with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
            yield PgConnCompat(conn)
        return

    sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(sqlite_path, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
