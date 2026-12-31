import os
import sqlite3
from contextlib import closing
from pathlib import Path

DEFAULT_PORT = 8765


class Settings:
    def __init__(self, path: Path | None = None):
        local = Path(os.environ.get("LOCALAPPDATA") or Path.home())
        directory = Path(os.environ.get("POCKETBRIDGE_DATA_DIR") or local / "PocketBridge")
        self.path = path if path is not None else directory / "settings.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value INTEGER NOT NULL)")

    @property
    def port(self) -> int:
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT value FROM settings WHERE key = 'port'").fetchone()
        return row[0] if row else DEFAULT_PORT

    @port.setter
    def port(self, value: int) -> None:
        if not 1024 <= value <= 65535:
            raise ValueError("Choose a port between 1024 and 65535.")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('port', ?)", (value,))
