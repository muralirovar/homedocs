"""SQLite storage. One table per form, created and extended automatically from the schema."""
from __future__ import annotations

import sqlite3
import tempfile
import uuid
import zipfile
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

from . import storage


class Store:
    def __init__(self, db_path, schema: dict, docs_dir=None):
        self.path = Path(db_path)
        self.schema = schema
        self.docs_dir = Path(docs_dir) if docs_dir else self.path.parent / "documents"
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
            c.execute(
                "CREATE TABLE IF NOT EXISTS attachments ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, module TEXT NOT NULL, record_id INTEGER NOT NULL, "
                "filename TEXT NOT NULL, stored TEXT NOT NULL, caption TEXT, uploaded_at TEXT NOT NULL, content TEXT)"
            )
            if "content" not in {r["name"] for r in c.execute("PRAGMA table_info(attachments)")}:
                c.execute("ALTER TABLE attachments ADD COLUMN content TEXT")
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
        if self.attachments(key, rid):
            try:
                self.refile_record(key, rid)  # title or year changed -> files follow
            except OSError:
                pass
        return rid

    def delete(self, key: str, rid: int) -> None:
        self._module(key)
        for att in self.attachments(key, rid):
            self.delete_attachment(att["id"])
        with closing(self._conn()) as c:
            c.execute(f'DELETE FROM "{key}" WHERE id = ?', (rid,))
            c.commit()

    # -- documents and pictures ---------------------------------------------
    @property
    def photo_dir(self) -> Path:  # where uploads were kept before the readable folder layout
        return self.path.parent / "photos"

    def _locate(self, stored: str) -> Path | None:
        for root in (self.docs_dir, self.photo_dir):
            target = storage.inside(root, stored)
            if target is not None and target.is_file():
                return target
        return None

    def add_attachment(self, key: str, rid: int, filename: str, data: bytes, ext: str, caption: str = "") -> int:
        """Store already-validated bytes (see core.photos) in the readable folder layout."""
        mod = self._module(key)
        if ext not in ("jpg", "png", "pdf"):
            raise ValueError("unsupported attachment type")
        rec = self.get(key, rid) or {}
        stem = Path(filename or "document").stem or "document"
        rel = storage.unique(self.docs_dir, storage.relative_path(mod, rec, f"{stem}.{ext}"))
        target = storage.inside(self.docs_dir, rel)
        if target is None:
            raise ValueError("bad file name")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        name = Path(filename or "document").name[:120] or "document"
        with closing(self._conn()) as c:
            cur = c.execute(
                "INSERT INTO attachments (module, record_id, filename, stored, caption, uploaded_at, content) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (key, rid, name, rel, (caption or "").strip()[:300], self._now(), self._read_text(data, ext)))
            c.commit()
            return cur.lastrowid

    @staticmethod
    def _read_text(data: bytes, ext: str) -> str:
        """Text inside a PDF so documents can be searched by content ('' for scans and pictures)."""
        if ext != "pdf":
            return ""
        try:
            from .pdfimport import extract_text
            return extract_text(data)[:200_000]
        except Exception:
            return ""

    def index_documents(self, limit: int = 30) -> int:
        """Read the text of PDFs uploaded before search existed. Returns how many were indexed."""
        with closing(self._conn()) as c:
            todo = [dict(r) for r in c.execute("SELECT * FROM attachments WHERE content IS NULL LIMIT ?", (limit,))]
        for att in todo:
            target = self._locate(att["stored"])
            text = self._read_text(target.read_bytes(), "pdf") if target and att["stored"].endswith(".pdf") else ""
            with closing(self._conn()) as c:
                c.execute("UPDATE attachments SET content = ? WHERE id = ?", (text, att["id"]))
                c.commit()
        return len(todo)

    def attachments(self, key: str | None = None, rid: int | None = None, kind: str | None = None) -> list[dict]:
        """kind='pdf' for imported PDFs, kind='image' for pictures, None for both."""
        rows = self._attachments(key, rid)
        if kind == "pdf":
            return [r for r in rows if r["stored"].endswith(".pdf")]
        if kind == "image":
            return [r for r in rows if not r["stored"].endswith(".pdf")]
        return rows

    def _attachments(self, key: str | None = None, rid: int | None = None) -> list[dict]:
        sql, args = "SELECT * FROM attachments", []
        conds = []
        if key is not None:
            self._module(key)
            conds.append("module = ?"); args.append(key)
        if rid is not None:
            conds.append("record_id = ?"); args.append(rid)
        if conds:
            sql += " WHERE " + " AND ".join(conds)
        with closing(self._conn()) as c:
            return [dict(r) for r in c.execute(sql + " ORDER BY id", args)]

    def attachment_bytes(self, att: dict) -> bytes | None:
        target = self._locate(att["stored"])  # never reads outside the document folders
        return target.read_bytes() if target else None

    def _prune(self, folder: Path) -> None:
        """Remove now-empty folders up to (not including) the document root."""
        root = self.docs_dir.resolve()
        folder = folder.resolve()
        while folder != root and root in folder.parents:
            try:
                folder.rmdir()
            except OSError:
                break
            folder = folder.parent

    def refile_record(self, key: str, rid: int) -> int:
        """Move this record's files to where the folder rules say they belong now (new title, year, or old layout)."""
        mod = self._module(key)
        rec = self.get(key, rid)
        if not rec:
            return 0
        moved = 0
        for att in self.attachments(key, rid):
            src = self._locate(att["stored"])
            if src is None:
                continue
            uploaded = date.fromisoformat(att["uploaded_at"][:10]) if att.get("uploaded_at") else None
            fname = f"{Path(att['filename']).stem}{src.suffix}"
            rel = storage.relative_path(mod, rec, fname, uploaded)
            rel = storage.unique(self.docs_dir, rel, keep=src)
            dest = storage.inside(self.docs_dir, rel)
            if dest is None or dest.resolve() == src.resolve():
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            src.replace(dest)
            with closing(self._conn()) as c:
                c.execute("UPDATE attachments SET stored = ? WHERE id = ?", (rel, att["id"]))
                c.commit()
            if self.docs_dir.resolve() in src.resolve().parents:
                self._prune(src.parent)
            moved += 1
        return moved

    def refile_all(self) -> int:
        """Organize every stored document (also migrates files uploaded before the folder layout existed)."""
        seen = {(a["module"], a["record_id"]) for a in self.attachments()}
        return sum(self.refile_record(k, r) for k, r in sorted(seen) if k in self.schema["modules"])

    def set_caption(self, att_id: int, caption: str) -> None:
        with closing(self._conn()) as c:
            c.execute("UPDATE attachments SET caption = ? WHERE id = ?", ((caption or "").strip()[:300], att_id))
            c.commit()

    def delete_attachment(self, att_id: int) -> None:
        with closing(self._conn()) as c:
            row = c.execute("SELECT * FROM attachments WHERE id = ?", (att_id,)).fetchone()
            if not row:
                return
            c.execute("DELETE FROM attachments WHERE id = ?", (att_id,))
            c.commit()
        target = self._locate(row["stored"])
        if target:
            target.unlink(missing_ok=True)
            self._prune(target.parent)

    def photos_zip(self) -> bytes:
        buf = tempfile.SpooledTemporaryFile(max_size=50 * 1024 * 1024)
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
            for att in self.attachments():
                data = self.attachment_bytes(att)
                if data is not None:
                    label = self.schema["modules"].get(att["module"], {}).get("label", att["module"])
                    z.writestr(f"{label}/{att['record_id']}-{att['filename']}".replace("..", "_"), data)
        buf.seek(0)
        return buf.read()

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
