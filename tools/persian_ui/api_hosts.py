"""Persistent allowlist for API hosts managed from the Persian UI."""
from __future__ import annotations

import ipaddress
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from threading import RLock


_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_LOCK = RLock()


def normalize_host(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("دامنه باید نام میزبان باشد.")
    host = value.strip().rstrip(".")
    if not host or any(char in host for char in "/\\:@?#"):
        raise ValueError("فقط نام دامنه را وارد کنید؛ مسیر و پروتکل لازم نیست.")
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        pass
    else:
        raise ValueError("ثبت نشانی IP مجاز نیست؛ فقط دامنهٔ عمومی ثبت کنید.")
    try:
        host = host.encode("idna").decode("ascii").lower()
    except UnicodeError:
        raise ValueError("نام دامنه معتبر نیست.") from None
    labels = host.split(".")
    if len(host) > 253 or len(labels) < 2 or any(not _LABEL.fullmatch(label) for label in labels):
        raise ValueError("نام دامنهٔ عمومی معتبری وارد کنید.")
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise ValueError("دامنه‌های محلی و داخلی قابل ثبت نیستند.")
    return host


class ApiHostRegistry:
    """Stores explicitly trusted hostnames in the UI's persistent SQLite state."""

    def __init__(self, path: Path, bootstrap_hosts: str = ""):
        self.path = Path(path)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS api_allowed_hosts (
                    host TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS api_host_bootstrap (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)
            imported = connection.execute(
                "SELECT 1 FROM api_host_bootstrap WHERE id = 1"
            ).fetchone()
        # Migrate the old Compose allowlist once. Future additions and removals
        # are managed in this persistent registry, not by environment changes.
        if not imported:
            with _LOCK:
                for item in bootstrap_hosts.split(","):
                    if item.strip():
                        try:
                            self.add(item)
                        except ValueError:
                            continue
                with closing(sqlite3.connect(self.path)) as connection, connection:
                    connection.execute("INSERT OR IGNORE INTO api_host_bootstrap (id) VALUES (1)")

    def list(self) -> list[str]:
        with _LOCK, closing(sqlite3.connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT host FROM api_allowed_hosts ORDER BY host"
            ).fetchall()
        return [row[0] for row in rows]

    def contains(self, host: str) -> bool:
        normalized = normalize_host(host)
        with _LOCK, closing(sqlite3.connect(self.path)) as connection:
            row = connection.execute(
                "SELECT 1 FROM api_allowed_hosts WHERE host = ?", (normalized,)
            ).fetchone()
        return row is not None

    def add(self, host: str) -> str:
        normalized = normalize_host(host)
        with _LOCK, closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute(
                "INSERT OR IGNORE INTO api_allowed_hosts (host) VALUES (?)", (normalized,)
            )
        return normalized

    def remove(self, host: str) -> bool:
        normalized = normalize_host(host)
        with _LOCK, closing(sqlite3.connect(self.path)) as connection, connection:
            cursor = connection.execute(
                "DELETE FROM api_allowed_hosts WHERE host = ?", (normalized,)
            )
        return cursor.rowcount > 0
