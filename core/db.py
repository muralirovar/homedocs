"""SQLite storage. One table per form, created and extended automatically from the schema."""
from __future__ import annotations

import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime
from pathlib import Path


class Store:
    def __init__(self, db_path, schema: dict):
        self.path = Path(db_path)
        self.schema = schema
        self.path.parent.mkdir(parents=True, exist_ok=True)

    # -- plumbing -----------------------------------------------------------
    def _conn(self):
        conn = sqlite3.connect(self.path, timeout=15)
        conn.row_factory = sqlite3.Row
        return conn

    @staticmethod
    def _now() -> str:
        return datetime.now().isoformat(timespec="seconds")

    def _module(self, key: str) -> dict:
        return self.schema["modules"][key]  # KeyError for unknown forms = no SQL injection

    # -- setup --------------------------------------------------------------
    def init(self) -> None:
        with closing(self._conn()) as c:
            for key, mod in self.schema["modules"].items():
                cols = ", ".join(f'"{f["key"]}" {self._sql_type(f)}' for f in mod["fields"])
                c.execute(
                    f'CREATE TABLE IF NOT EXISTS "{key}" ('
                    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                    "created_at TEXT NOT NULL, updated_at TEXT NOT NULL, " + cols + ")"
                )
                existing = {r["name"] for r in c.execute(f'PRAGMA table_info("{key}")')}
                for f in mod["fields"]:
                    if f["key"] not in existing:
                        c.execute(f'ALTER TABLE "{key}" ADD COLUMN "{f["key"]}" {self._sql_type(f)}')
            c.commit()

    @staticmethod
    def _sql_type(field: dict) -> str:
        return "REAL" if field["type"] == "number" else "TEXT"

    # -- CRUD ---------------------------------------------------------------
    def list(self, key: str, search: str | None = None) -> list[dict]:
        self._module(key)
        with closing(self._conn()) as c:
            rows = [dict(r) for r in c.execute(f'SELECT * FROM "{key}" ORDER BY id')]
        if search:
            needle = search.lower()
            rows = [r for r in rows if any(needle in str(v).lower() for v in r.values() if v is not None)]
        return rows

    def get(self, key: str, rid: int) -> dict | None:
        self._module(key)
        with closing(self._conn()) as c:
            row = c.execute(f'SELECT * FROM "{key}" WHERE id = ?', (rid,)).fetchone()
        return dict(row) if row else None

    def count(self, key: str) -> int:
        self._module(key)
        with closing(self._conn()) as c:
            return c.execute(f'SELECT COUNT(*) FROM "{key}"').fetchone()[0]

    def save(self, key: str, values: dict, rid: int | None = None) -> int:
        mod = self._module(key)
        names = [f["key"] for f in mod["fields"]]
        data = [values.get(n) for n in names]
        now = self._now()
        with closing(self._conn()) as c:
            if rid is None:
                cols = ", ".join(f'"{n}"' for n in names)
                marks = ", ".join("?" for _ in names)
                cur = c.execute(
                    f'INSERT INTO "{key}" (created_at, updated_at, {cols}) VALUES (?, ?, {marks})',
                    [now, now, *data],
                )
                rid = cur.lastrowid
            else:
                sets = ", ".join(f'"{n}" = ?' for n in names)
                c.execute(f'UPDATE "{key}" SET updated_at = ?, {sets} WHERE id = ?', [now, *data, rid])
            c.commit()
        return rid

    def delete(self, key: str, rid: int) -> None:
        self._module(key)
        with closing(self._conn()) as c:
            c.execute(f'DELETE FROM "{key}" WHERE id = ?', (rid,))
            c.commit()

    # -- backups ------------------------------------------------------------
    def _backup_to(self, dest: Path) -> None:
        with closing(self._conn()) as src, closing(sqlite3.connect(dest)) as dst:
            src.backup(dst)

    def backup_bytes(self) -> bytes:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "home_records.db"
            self._backup_to(dest)
            return dest.read_bytes()

    def daily_backup(self, keep: int = 14) -> Path | None:
        """Write data/backups/home_records-YYYYMMDD.db once a day; keep the newest `keep`."""
        folder = self.path.parent / "backups"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"home_records-{datetime.now():%Y%m%d}.db"
        created = None
        if not target.exists():
            self._backup_to(target)
            created = target
        for old in sorted(folder.glob("home_records-*.db"))[:-keep]:
            old.unlink(missing_ok=True)
        return created
