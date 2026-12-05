"""AppDrop-owned inventory and bounded local transaction history."""

import sqlite3
from contextlib import closing
from pathlib import Path

HISTORY_LIMIT = 100

APP_COLUMNS = (
    "id", "format", "name", "version", "source", "size", "path", "device", "inode",
    "launcher", "launcher_device", "launcher_inode", "icon",
)
_MIGRATIONS = {
    "launcher_device": "INTEGER",
    "launcher_inode": "INTEGER",
    "icon": "TEXT",
}


class Registry:
    def __init__(self, directory: Path):
        self.directory = directory
        self.path = directory / "registry.sqlite3"

    def connect(self):
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS apps (
                id TEXT PRIMARY KEY, format TEXT NOT NULL, name TEXT NOT NULL,
                version TEXT NOT NULL, source TEXT NOT NULL, size INTEGER,
                path TEXT, device INTEGER, inode INTEGER, launcher TEXT, launcher_device INTEGER,
                launcher_inode INTEGER, icon TEXT
            );
            CREATE TABLE IF NOT EXISTS history (
                id INTEGER PRIMARY KEY, time TEXT DEFAULT CURRENT_TIMESTAMP,
                operation TEXT NOT NULL, name TEXT NOT NULL, result TEXT NOT NULL,
                log TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY, value TEXT NOT NULL
            );
        """)
        columns = {column["name"] for column in connection.execute("PRAGMA table_info(apps)")}
        with connection:
            for name, kind in _MIGRATIONS.items():
                if name not in columns:
                    connection.execute(f"ALTER TABLE apps ADD COLUMN {name} {kind}")
        return closing(connection)

    def list_apps(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM apps ORDER BY name COLLATE NOCASE")]

    def save(self, record):
        """Insert an app from a mapping of column names; missing columns are stored as NULL."""
        if not isinstance(record, dict):
            record = dict(zip(APP_COLUMNS, record))
        unknown = set(record) - set(APP_COLUMNS)
        if unknown:
            raise ValueError(f"Unknown registry columns: {', '.join(sorted(unknown))}")
        values = [record.get(column) for column in APP_COLUMNS]
        with self.connect() as db, db:
            db.execute(
                f"INSERT INTO apps ({', '.join(APP_COLUMNS)}) VALUES ({', '.join('?' * len(APP_COLUMNS))})",
                values,
            )

    def forget(self, app_id):
        with self.connect() as db, db:
            db.execute("DELETE FROM apps WHERE id = ?", (app_id,))

    def begin(self, operation, name):
        with self.connect() as db, db:
            return db.execute(
                "INSERT INTO history(operation, name, result) VALUES (?, ?, 'Running')", (operation, name)
            ).lastrowid

    def finish(self, transaction, result, log):
        with self.connect() as db, db:
            db.execute("UPDATE history SET result = ?, log = ? WHERE id = ?", (result, log[-32000:], transaction))
            db.execute(
                "DELETE FROM history WHERE id NOT IN (SELECT id FROM history ORDER BY id DESC LIMIT ?)",
                (HISTORY_LIMIT,),
            )

    def recover(self):
        with self.connect() as db, db:
            return db.execute("UPDATE history SET result = 'Interrupted' WHERE result = 'Running'").rowcount

    def history(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM history ORDER BY id DESC")]

    def clear_history(self):
        with self.connect() as db, db:
            db.execute("DELETE FROM history WHERE result != 'Running'")

    def get(self, key, default):
        with self.connect() as db:
            row = db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else default

    def set(self, key, value):
        with self.connect() as db, db:
            db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, value))

    def unset(self, key):
        with self.connect() as db, db:
            db.execute("DELETE FROM settings WHERE key = ?", (key,))
