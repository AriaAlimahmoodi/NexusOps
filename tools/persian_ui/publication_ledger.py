"""Durable idempotency ledger for controlled gateway publications."""
from __future__ import annotations

import json
import hashlib
import sqlite3
from contextlib import closing
from pathlib import Path
from time import time


class PublicationInProgress(RuntimeError):
    """The same approved artifact is pending or requires recovery."""


def _owner_key(owner: str) -> str:
    return hashlib.sha256(owner.encode("utf-8")).hexdigest()


class PublicationLedger:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=30)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("""
                CREATE TABLE IF NOT EXISTS gateway_publications (
                    owner TEXT NOT NULL,
                    artifact_digest TEXT NOT NULL,
                    state TEXT NOT NULL CHECK(state IN ('publishing', 'published')),
                    receipt TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    dataset_id TEXT,
                    alias TEXT,
                    previous_index TEXT,
                    candidate_index TEXT,
                    expected_count INTEGER,
                    incoming_count INTEGER,
                    PRIMARY KEY(owner, artifact_digest)
                )
            """)
            columns = {row[1] for row in db.execute("PRAGMA table_info(gateway_publications)")}
            for name, declaration in (
                ("dataset_id", "TEXT"), ("alias", "TEXT"), ("previous_index", "TEXT"),
                ("candidate_index", "TEXT"), ("expected_count", "INTEGER"),
                ("incoming_count", "INTEGER"),
            ):
                if name not in columns:
                    db.execute(f"ALTER TABLE gateway_publications ADD COLUMN {name} {declaration}")
            db.commit()

    def record_candidate(self, owner: str, artifact_digest: str, intent: dict) -> None:
        owner_key = _owner_key(owner)
        with closing(sqlite3.connect(self.path, timeout=30, isolation_level=None)) as db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            changed = db.execute(
                "UPDATE gateway_publications SET dataset_id=?,alias=?,previous_index=?,"
                "candidate_index=?,expected_count=?,incoming_count=?,updated_at=? "
                "WHERE owner=? AND artifact_digest=? AND state='publishing'",
                (intent["dataset_id"], intent["alias"], intent["previous_index"],
                 intent["candidate_index"], intent["expected_count"], intent["incoming_count"], time(),
                 owner_key, artifact_digest),
            ).rowcount
            if changed != 1:
                db.rollback()
                raise RuntimeError("Publication intent could not be persisted.")
            db.commit()

    def pending(self, owner: str, artifact_digest: str) -> dict | None:
        owner_key = _owner_key(owner)
        with closing(sqlite3.connect(self.path, timeout=30)) as db:
            row = db.execute(
                "SELECT state,dataset_id,alias,previous_index,candidate_index,expected_count,incoming_count "
                "FROM gateway_publications WHERE owner=? AND artifact_digest=?",
                (owner_key, artifact_digest),
            ).fetchone()
        if row is None:
            return None
        return dict(zip(("state","dataset_id","alias","previous_index","candidate_index","expected_count","incoming_count"), row))

    def claim(self, owner: str, artifact_digest: str) -> dict | None:
        """Return prior receipt for replay; otherwise reserve or reject safely."""
        now = time()
        owner_key = _owner_key(owner)
        with closing(sqlite3.connect(self.path, timeout=30, isolation_level=None)) as db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT state, receipt FROM gateway_publications WHERE owner=? AND artifact_digest=?",
                (owner_key, artifact_digest),
            ).fetchone()
            if row:
                db.commit()
                if row[0] == "published" and row[1]:
                    return json.loads(row[1])
                raise PublicationInProgress("Publication is pending or needs recovery.")
            db.execute(
                "INSERT INTO gateway_publications(owner,artifact_digest,state,created_at,updated_at) VALUES(?,?,'publishing',?,?)",
                (owner_key, artifact_digest, now, now),
            )
            db.commit()
        return None

    def complete(self, owner: str, artifact_digest: str, receipt: dict) -> None:
        serialized = json.dumps(receipt, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        owner_key = _owner_key(owner)
        with closing(sqlite3.connect(self.path, timeout=30, isolation_level=None)) as db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            changed = db.execute(
                "UPDATE gateway_publications SET state='published',receipt=?,updated_at=? "
                "WHERE owner=? AND artifact_digest=? AND state='publishing'",
                (serialized, time(), owner_key, artifact_digest),
            ).rowcount
            if changed != 1:
                db.rollback()
                raise RuntimeError("Publication ledger reservation was lost.")
            db.commit()
