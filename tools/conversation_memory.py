"""Owner-bound preference storage. Trusted application code supplies the authenticated owner."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

STYLES = frozenset({"formal", "academic", "conversational", "educational", "concise", "detailed"})


class PreferenceMemory:
    """Bind on the server after authentication. No user/owner argument on individual operations."""

    def __init__(self, path: Path, authenticated_owner: str):
        if not authenticated_owner:
            raise PermissionError("An authenticated owner is required.")
        self._owner = authenticated_owner
        self._path = path
        with self._connection() as db:
            db.execute("CREATE TABLE IF NOT EXISTS v1_memory_policy (owner TEXT PRIMARY KEY, enabled INTEGER NOT NULL)")
            db.execute("""CREATE TABLE IF NOT EXISTS v1_style_memory
                (owner TEXT PRIMARY KEY, style TEXT NOT NULL, conversation TEXT NOT NULL, message TEXT NOT NULL,
                 revision INTEGER NOT NULL, updated TEXT NOT NULL, expires TEXT)""")

    @contextmanager
    def _connection(self):
        with closing(sqlite3.connect(self._path)) as db, db:
            yield db

    def enable(self):
        with self._connection() as db:
            db.execute("INSERT OR REPLACE INTO v1_memory_policy VALUES (?, 1)", (self._owner,))

    def disable(self):
        with self._connection() as db:
            db.execute("DELETE FROM v1_memory_policy WHERE owner=?", (self._owner,))
            db.execute("DELETE FROM v1_style_memory WHERE owner=?", (self._owner,))

    def forget(self):
        with self._connection() as db:
            return db.execute("DELETE FROM v1_style_memory WHERE owner=?", (self._owner,)).rowcount == 1

    def remember_style(self, style, conversation, message, *, expires: datetime | None = None):
        if style not in STYLES or not conversation or not message:
            raise ValueError("Invalid preference or provenance.")
        if expires is not None and expires.utcoffset() is None:
            raise ValueError("Expiry must include a timezone.")
        expiry = expires.astimezone(timezone.utc).isoformat() if expires else None
        now = datetime.now(timezone.utc).isoformat()
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT enabled FROM v1_memory_policy WHERE owner=?", (self._owner,)).fetchone():
                raise PermissionError("Persistent preferences are disabled.")
            db.execute("""INSERT INTO v1_style_memory VALUES (?, ?, ?, ?, 1, ?, ?)
                ON CONFLICT(owner) DO UPDATE SET style=excluded.style, conversation=excluded.conversation,
                message=excluded.message, revision=revision+1, updated=excluded.updated, expires=excluded.expires
                WHERE style<>excluded.style OR expires IS NOT excluded.expires""",
                       (self._owner, style, conversation, message, now, expiry))

    def inspect(self):
        with self._connection() as db:
            db.row_factory = sqlite3.Row
            row = db.execute("""SELECT style, conversation, message, revision, updated, expires
                FROM v1_style_memory JOIN v1_memory_policy USING(owner) WHERE owner=? AND enabled=1
                AND (expires IS NULL OR expires>?)""", (self._owner, datetime.now(timezone.utc).isoformat())).fetchone()
            return dict(row) if row else None
