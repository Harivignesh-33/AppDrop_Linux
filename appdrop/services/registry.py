"""AppDrop-owned inventory and bounded local transaction history."""

import sqlite3
from contextlib import closing
from pathlib import Path


class Registry:
    def __init__(self, directory: Path):
        self.directory = directory
        self.path = directory / "registry.sqlite3"

    def connect(self):
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS apps (
                id TEXT PRIMARY KEY, format TEXT NOT NULL, name TEXT NOT NULL,
                version TEXT NOT NULL, source TEXT NOT NULL, size INTEGER,
                path TEXT, device INTEGER, inode INTEGER, launcher TEXT, launcher_device INTEGER, launcher_inode INTEGER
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
            if "launcher_device" not in columns:
                connection.execute("ALTER TABLE apps ADD COLUMN launcher_device INTEGER")
            if "launcher_inode" not in columns:
                connection.execute("ALTER TABLE apps ADD COLUMN launcher_inode INTEGER")
        return closing(connection)

    def list_apps(self):
        with self.connect() as db:
            return list(db.execute("SELECT * FROM apps ORDER BY name COLLATE NOCASE"))

    def save(self, record):
        with self.connect() as db, db:
            db.execute("INSERT INTO apps VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", record)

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
            db.execute("DELETE FROM history WHERE id NOT IN (SELECT id FROM history ORDER BY id DESC LIMIT 100)")

    def recover(self):
        with self.connect() as db, db:
            db.execute("UPDATE history SET result = 'Interrupted' WHERE result = 'Running'")

    def history(self):
        with self.connect() as db:
            return list(db.execute("SELECT * FROM history ORDER BY id DESC"))

    def get(self, key, default):
        with self.connect() as db:
            row = db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else default

    def set(self, key, value):
        with self.connect() as db, db:
            db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, value))
