"""Owner-bound preference storage. Trusted application code supplies the authenticated owner."""
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3

STYLES = frozenset({"formal", "academic", "conversational", "educational", "concise", "detailed"})


def _filter_shape(node):
    """Describe the validated filter without copying values into persistent memory."""
    field = node.get("field")
    field_name = field.get("name") if isinstance(field, dict) else field
    if isinstance(field_name, str) and isinstance(node.get("operator"), str):
        return {"field": field_name, "operator": node["operator"]}
    children = node.get("children", node.get("conditions"))
    if isinstance(children, (list, tuple)) and node.get("logic") in {"and", "or"}:
        return {"logic": node["logic"], "children": [_filter_shape(child) for child in children if isinstance(child, dict)]}
    return {}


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

            db.execute("""CREATE TABLE IF NOT EXISTS v1_evidence_memory (
                owner TEXT NOT NULL, request_id TEXT NOT NULL, conversation_id TEXT NOT NULL,
                recorded TEXT NOT NULL, expires TEXT NOT NULL, payload TEXT NOT NULL,
                PRIMARY KEY(owner, request_id))""")

            db.execute("""CREATE TABLE IF NOT EXISTS v1_transcript_memory (
                owner TEXT NOT NULL, conversation TEXT NOT NULL, recorded TEXT NOT NULL,
                expires TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(owner, conversation))""")

    def archive_transcript(self, conversation_id, turns):
        """Explicit owner request; bounded dialogue text, no raw tool or model payloads."""
        keys = {"request_id", "intent", "status", "user", "assistant", "source_request_id"}
        if not isinstance(conversation_id, str) or not conversation_id or len(conversation_id) > 64:
            raise ValueError("Invalid conversation ID.")
        if not 1 <= len(turns) <= 32:
            raise ValueError("No archivable dialogue or transcript too large.")
        if any(set(turn) != keys or not all(isinstance(turn[k], str) for k in keys-{"source_request_id"})
               or len(turn["user"]) > 4000 or len(turn["assistant"]) > 16000
               or turn["status"] in {"unauthorized", "infrastructure_failure", "rejected"}
               or turn["intent"] == "memory"
               or turn["source_request_id"] is not None and not isinstance(turn["source_request_id"], str)
               for turn in turns):
            raise ValueError("Invalid transcript.")
        now = datetime.now(timezone.utc)
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM v1_memory_policy WHERE owner=? AND enabled=1", (self._owner,)).fetchone():
                raise PermissionError("Persistent memory is disabled.")
            db.execute("""INSERT INTO v1_transcript_memory VALUES (?,?,?,?,?)
                ON CONFLICT(owner, conversation) DO UPDATE SET recorded=excluded.recorded,
                expires=excluded.expires, payload=excluded.payload""",
                (self._owner, conversation_id, now.isoformat(),
                 (now + timedelta(days=7)).isoformat(), json.dumps(turns,ensure_ascii=False)))
            db.execute("""DELETE FROM v1_transcript_memory WHERE owner=? AND
                (expires<=? OR conversation NOT IN (SELECT conversation FROM v1_transcript_memory WHERE owner=?
                ORDER BY recorded DESC,conversation DESC LIMIT 20))""", (self._owner,now.isoformat(),self._owner))

    def list_transcripts(self):
        with self._connection() as db:
            rows = db.execute("""SELECT conversation, recorded, expires FROM v1_transcript_memory
                JOIN v1_memory_policy USING(owner) WHERE owner=? AND enabled=1 AND expires>?
                ORDER BY recorded DESC,conversation DESC LIMIT 20""",
                (self._owner,datetime.now(timezone.utc).isoformat())).fetchall()
        return [dict(conversation_id=r[0], recorded=r[1], expires=r[2], historical=True) for r in rows]

    def read_transcript(self, conversation_id):
        with self._connection() as db:
            row = db.execute("""SELECT recorded,expires,payload FROM v1_transcript_memory
                JOIN v1_memory_policy USING(owner) WHERE owner=? AND conversation=? AND enabled=1 AND expires>?""",
                (self._owner,conversation_id,datetime.now(timezone.utc).isoformat())).fetchone()
        return dict(conversation_id=conversation_id,recorded=row[0],expires=row[1],
                    historical=True,turns=json.loads(row[2])) if row else None

    def forget_transcript(self, conversation_id):
        with self._connection() as db:
            return db.execute("DELETE FROM v1_transcript_memory WHERE owner=? AND conversation=?",
                              (self._owner,conversation_id)).rowcount == 1

    def archive_counts(self, request_id, conversation_id, results):
        """Compatibility entry point for callers requiring counts only."""
        results = tuple(results)
        if any(result.operation != "count" for result in results):
            raise ValueError("Only verified document counts can be archived.")
        self.archive_evidence(request_id, conversation_id, results)

    def archive_evidence(self, request_id, conversation_id, results):
        """Store verified summaries without raw texts, row values or filter values."""
        items = []
        for result in results:
            if not result.complete or result.status != "success":
                raise ValueError("Only complete verified evidence can be archived.")
            item = {"operation": result.operation, "dataset": result.dataset,
                    "scope": result.scope, "classification": result.classification,
                    "source": result.source, "trace_id": result.trace_id, "complete": True,
                    "constraints": [_filter_shape(node) for node in result.filters if isinstance(node, dict)]}
            total = result.data.get("total_documents")
            if result.operation == "count" and type(total) is int and total >= 0:
                item["total"] = total
            elif result.operation == "select" and type(total) is int and total >= 0:
                item["total"] = total
            elif result.operation == "group" and isinstance(result.data.get("buckets"), list):
                item["bucket_count"] = len(result.data["buckets"])
            elif (result.operation == "relationship" and
                  result.relationship in {"course_witness", "witness_market_skill"} and
                  isinstance(result.data.get("rows"), list)):
                item.update(relationship=result.relationship, row_count=len(result.data["rows"]))
            else:
                raise ValueError("Unsupported evidence summary.")
            items.append(item)
        if not items or len(items) > 4:
            raise ValueError("Invalid evidence archive size.")
        now = datetime.now(timezone.utc)
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM v1_memory_policy WHERE owner=? AND enabled=1", (self._owner,)).fetchone():
                raise PermissionError("Persistent memory is disabled.")
            db.execute("INSERT OR IGNORE INTO v1_evidence_memory VALUES (?,?,?,?,?,?)",
                       (self._owner, request_id, conversation_id, now.isoformat(),
                        (now + timedelta(days=7)).isoformat(), json.dumps(items)))
            db.execute("""DELETE FROM v1_evidence_memory WHERE owner=? AND
                (expires<=? OR request_id NOT IN (SELECT request_id FROM v1_evidence_memory WHERE owner=?
                ORDER BY recorded DESC, request_id DESC LIMIT 20))""", (self._owner, now.isoformat(), self._owner))

    def archived_count(self, request_id):
        with self._connection() as db:
            row = db.execute("""SELECT conversation_id, recorded, expires, payload FROM v1_evidence_memory
                JOIN v1_memory_policy USING(owner) WHERE owner=? AND request_id=? AND enabled=1 AND expires>?""",
                (self._owner, request_id, datetime.now(timezone.utc).isoformat())).fetchone()
        if row:
            return dict(request_id=request_id, conversation_id=row[0], recorded=row[1],
                        expires=row[2], historical=True, evidence=json.loads(row[3]))
        return None

    def list_archived_evidence(self):
        """Return at most twenty unexpired summaries for this authenticated owner."""
        with self._connection() as db:
            rows = db.execute("""SELECT request_id, conversation_id, recorded, expires, payload FROM v1_evidence_memory
                JOIN v1_memory_policy USING(owner) WHERE owner=? AND enabled=1 AND expires>?
                ORDER BY recorded DESC, request_id DESC LIMIT 20""",
                (self._owner, datetime.now(timezone.utc).isoformat())).fetchall()
        return [dict(request_id=row[0], conversation_id=row[1], recorded=row[2], expires=row[3],
                     historical=True, evidence=json.loads(row[4])) for row in rows]

    def forget_archived_count(self, request_id):
        with self._connection() as db:
            return db.execute("DELETE FROM v1_evidence_memory WHERE owner=? AND request_id=?",
                              (self._owner, request_id)).rowcount == 1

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

    def enabled(self):
        with self._connection() as db:
            return bool(db.execute("SELECT 1 FROM v1_memory_policy WHERE owner=? AND enabled=1", (self._owner,)).fetchone())

    def disable(self):
        with self._connection() as db:
            db.execute("DELETE FROM v1_evidence_memory WHERE owner=?", (self._owner,))
            db.execute("DELETE FROM v1_transcript_memory WHERE owner=?", (self._owner,))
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
