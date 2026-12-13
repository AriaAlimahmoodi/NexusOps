"""Bounded temporary state shared by UI processes on the same host."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from time import time
from uuid import uuid4

from tools.adapters.base import MAX_SOURCE_BYTES

MAX_PERSISTED_TEMPORARY_BYTES = 2 * MAX_SOURCE_BYTES


class TemporaryStorageFull(ValueError):
    """The shared temporary-draft database reached its byte ceiling."""


class TemporaryItems:
    def __init__(self, path: Path, namespace: str):
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = path
        self.namespace = namespace
        with closing(sqlite3.connect(path)) as connection, connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS temporary_items (
                    sequence INTEGER PRIMARY KEY,
                    namespace TEXT NOT NULL,
                    token TEXT NOT NULL UNIQUE,
                    expiry REAL NOT NULL,
                    payload TEXT NOT NULL,
                    owner TEXT
                )
            """)
            columns = {row[1] for row in connection.execute("PRAGMA table_info(temporary_items)")}
            if "owner" not in columns:
                connection.execute("ALTER TABLE temporary_items ADD COLUMN owner TEXT")

    def put(self, item, *, owner):
        token = uuid4().hex
        now = time()
        payload = json.dumps(item, ensure_ascii=False)
        payload_bytes = len(payload.encode("utf-8"))
        if payload_bytes > MAX_PERSISTED_TEMPORARY_BYTES:
            raise TemporaryStorageFull("Temporary draft database is full; retry after drafts expire.")
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("DELETE FROM temporary_items WHERE expiry <= ?", (now,))
            current_bytes = connection.execute(
                "SELECT COALESCE(SUM(length(CAST(payload AS BLOB))), 0) "
                "FROM temporary_items WHERE expiry > ?", (now,),
            ).fetchone()[0]
            if current_bytes + payload_bytes > MAX_PERSISTED_TEMPORARY_BYTES:
                raise TemporaryStorageFull(
                    "Temporary draft database is full; retry after drafts expire."
                )
            connection.execute(
                "INSERT INTO temporary_items (namespace, token, expiry, payload, owner) VALUES (?, ?, ?, ?, ?)",
                (self.namespace, token, now + 1800, payload, owner),
            )
            connection.execute("""
                DELETE FROM temporary_items
                WHERE namespace = ? AND sequence NOT IN (
                    SELECT sequence FROM temporary_items
                    WHERE namespace = ? ORDER BY sequence DESC LIMIT 8
                )
            """, (self.namespace, self.namespace))
        return token

    def get(self, token, *, owner):
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("DELETE FROM temporary_items WHERE expiry <= ?", (time(),))
            row = connection.execute("""
                SELECT payload FROM temporary_items
                WHERE namespace = ? AND token = ? AND expiry > ? AND owner = ?
            """, (self.namespace, token, time(), owner)).fetchone()
        if row is None:
            raise KeyError(token)
        return json.loads(row[0])
