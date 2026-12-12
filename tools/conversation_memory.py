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

            db.execute("""CREATE TABLE IF NOT EXISTS v1_named_memory
                (owner TEXT, kind TEXT, name TEXT, value TEXT NOT NULL, conversation TEXT NOT NULL,
                 message TEXT NOT NULL, revision INTEGER NOT NULL, updated TEXT NOT NULL,
                 expires TEXT, PRIMARY KEY(owner, kind, name))""")

    def remember(self, kind, name, value, conversation, message, *, expires=None):
        """Store allowlisted explicit facts. No free-text secrets or model instructions are accepted."""
        from tools.semantic_relationships import list_relationships
        from tools.metric_registry import METRIC_REGISTRY
        allowed = {"preference": {"language": {"en", "fa"}},
                   "fact": {"study_level": {"bachelor", "master", "doctoral"}},
                   "episode": {"reviewed_relationship": set(list_relationships()),
                               "reviewed_metric": {key for key, _ in METRIC_REGISTRY}}}
        if value not in allowed.get(kind, {}).get(name, ()) or not conversation or not message:
            raise ValueError("Unsupported memory.")
        if expires and expires.utcoffset() is None:
            raise ValueError("Timezone-aware expiry required.")
        until = expires.astimezone(timezone.utc).isoformat() if expires else None
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT enabled FROM v1_memory_policy WHERE owner=?", (self._owner,)).fetchone():
                raise PermissionError("Memory disabled.")
            db.execute("""INSERT INTO v1_named_memory VALUES (?,?,?,?,?,?,1,?,?)
                ON CONFLICT(owner,kind,name) DO UPDATE SET value=excluded.value,revision=revision+1,
                conversation=excluded.conversation,message=excluded.message,updated=excluded.updated,expires=excluded.expires
                WHERE value<>excluded.value OR expires IS NOT excluded.expires""",
                       (self._owner,kind,name,value,conversation,message,datetime.now(timezone.utc).isoformat(),until))

    def recall(self, kind, name):
        with self._connection() as db:
            row = db.execute("""SELECT value FROM v1_named_memory JOIN v1_memory_policy USING(owner)
                WHERE owner=? AND kind=? AND name=? AND enabled=1 AND (expires IS NULL OR expires>?)""",
                             (self._owner, kind, name, datetime.now(timezone.utc).isoformat())).fetchone()
            return row[0] if row else None

    def forget_named(self, kind, name):
        with self._connection() as db:
            return db.execute("DELETE FROM v1_named_memory WHERE owner=? AND kind=? AND name=?",
                              (self._owner, kind, name)).rowcount == 1

    @property
    def authenticated_owner(self) -> str:
        """Opaque owner binding obtained from the server credential store."""
        return self._owner

    @contextmanager
    def _connection(self):
        with closing(sqlite3.connect(self._path)) as db, db:
            yield db

    def enable(self):
        with self._connection() as db:
            db.execute("INSERT OR REPLACE INTO v1_memory_policy VALUES (?, 1)", (self._owner,))

    def disable(self):
        with self._connection() as db:
            db.execute("DELETE FROM v1_named_memory WHERE owner=?", (self._owner,))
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

class ConversationOwners:
    """Server-side credential provisioning and verification for an application SQLite path."""

    def __init__(self, path: Path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS v1_chat_owner (digest BLOB PRIMARY KEY, owner TEXT UNIQUE NOT NULL)")

    def provision(self):
        """Trusted enrollment operation; never exposed as a chat action."""
        from hashlib import sha256
        from secrets import token_urlsafe
        from uuid import uuid4
        token = token_urlsafe(32)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO v1_chat_owner VALUES (?, ?)", (sha256(token.encode()).digest(), uuid4().hex))
        return token

    def authenticate(self, token: str):
        from hashlib import sha256
        if not isinstance(token, str) or not 40 <= len(token) <= 64:
            raise PermissionError("Authentication required.")
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT owner FROM v1_chat_owner WHERE digest=?",
                             (sha256(token.encode()).digest(),)).fetchone()
        if row is None:
            raise PermissionError("Authentication required.")
        return PreferenceMemory(self.path, row[0])
