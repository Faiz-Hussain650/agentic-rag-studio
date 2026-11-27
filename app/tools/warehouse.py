"""
Read-only SQL access to the analytics warehouse.

Locally it's just a SQLite file standing in for something like Redshift or
BigQuery. The SQL is written by an LLM, so there are a few layers of safety:
read-only connection, an authorizer that blocks anything except reads,
a single SELECT only, a time limit, and a row cap.
"""

import re
import sqlite3
import time
from contextlib import closing

MAX_ROWS = 200
MAX_SECONDS = 5.0

ALLOWED_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
    getattr(sqlite3, "SQLITE_RECURSIVE", 33),  # for WITH RECURSIVE
}


class UnsafeQueryError(ValueError):
    pass


def validate_sql(sql):
    query = sql.strip().rstrip(";").strip()
    without_comments = re.sub(r"--[^\n]*|/\*.*?\*/", " ", query, flags=re.DOTALL).strip()

    if not without_comments:
        raise UnsafeQueryError("empty query")
    if ";" in without_comments:
        raise UnsafeQueryError("only one statement allowed")
    if without_comments.split(None, 1)[0].lower() not in ("select", "with"):
        raise UnsafeQueryError("only SELECT queries are allowed")
    return query


def only_reads(action, *args):
    return sqlite3.SQLITE_OK if action in ALLOWED_ACTIONS else sqlite3.SQLITE_DENY


class Warehouse:
    def __init__(self, path):
        self.path = path

    def _connect(self):
        if not self.path.exists():
            raise FileNotFoundError(f"no warehouse at {self.path} - run `python -m scripts.seed_warehouse` first")
        conn = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def list_tables(self):
        with closing(self._connect()) as conn:
            names = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
            tables = []
            for row in names:
                count = conn.execute(f'SELECT COUNT(*) FROM "{row["name"]}"').fetchone()[0]
                tables.append({"table": row["name"], "rows": count})
            return tables

    def describe_table(self, table):
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", table):
            raise ValueError("invalid table name")

        with closing(self._connect()) as conn:
            columns = conn.execute(f'PRAGMA table_info("{table}")').fetchall()
            if not columns:
                raise ValueError(f"unknown table: {table}")
            sample = conn.execute(f'SELECT * FROM "{table}" LIMIT 3').fetchall()
            return {
                "table": table,
                "columns": [{"name": c["name"], "type": c["type"]} for c in columns],
                "sample_rows": [dict(r) for r in sample],
            }

    def run_sql(self, sql):
        query = validate_sql(sql)
        conn = self._connect()
        try:
            conn.set_authorizer(only_reads)
            deadline = time.monotonic() + MAX_SECONDS
            # returning non-zero from the progress handler aborts the query
            conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)

            cursor = conn.execute(query)
            rows = cursor.fetchmany(MAX_ROWS + 1)
            columns = [d[0] for d in cursor.description or []]
        except sqlite3.DatabaseError as e:
            raise ValueError(f"SQL error: {e}") from e
        finally:
            conn.close()

        return {
            "sql": query,
            "columns": columns,
            "rows": [list(r) for r in rows[:MAX_ROWS]],
            "row_count": min(len(rows), MAX_ROWS),
            "truncated": len(rows) > MAX_ROWS,
        }
