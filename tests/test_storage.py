import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import storage  # noqa: E402
from core.db import Store  # noqa: E402
from core.schema import load_schema  # noqa: E402

SCHEMA = load_schema(Path(__file__).resolve().parent.parent / "schema.yaml")
D = date(2026, 12, 3)


def mk(tmp):
    s = Store(Path(tmp) / "x.db", SCHEMA, docs_dir=Path(tmp) / "docs")
    s.init()
    return s


class StorageTests(unittest.TestCase):
    def test_layout_rules(self):
        ins = SCHEMA["modules"]["insurance_policies"]
        rel = storage.relative_path(ins, {"policy_name": "Acme: Home/Auto", "renewal_date": "2027-03-01"}, "dec.pdf", D)
        self.assertEqual(rel, "Insurance/Insurance policies/2027/2026-12-03 Acme Home Auto - dec.pdf")
        ids = SCHEMA["modules"]["identity_documents"]
        rel = storage.relative_path(ids, {"document": "Passport"}, "scan.jpg", D)
        self.assertEqual(rel, "Legal & Estate/IDs and certificates/Passport/2026-12-03 scan.jpg")
        hsa = SCHEMA["modules"]["health_receipts"]
        self.assertIn("/2025/", storage.relative_path(hsa, {"description": "Dentist", "tax_year": "2025"}, "r.pdf", D))
        home = SCHEMA["modules"]["home_docs_by_year"]
        self.assertIn("/2024/", storage.relative_path(home, {"title": "2024 folder", "year": "2024"}, "a.pdf", D))
        tax = SCHEMA["modules"]["property_tax_hoa"]
        self.assertIn("/2026/", storage.relative_path(tax, {"item": "County tax", "due_date": "2026-09-30"}, "a.pdf", D))

    def test_names_are_safe(self):
        self.assertEqual(storage.clean_name("../../etc/passwd"), "etc passwd")
        self.assertNotIn("..", storage.clean_name("a..b"))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(storage.inside(Path(tmp), "../outside.txt"))

    def test_upload_move_and_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = mk(tmp)
            rid = s.save("health_receipts", {"description": "Dentist", "tax_year": "2025"})
            a1 = s.add_attachment("health_receipts", rid, "r.pdf", b"%PDF-one", "pdf")
            s.add_attachment("health_receipts", rid, "r.pdf", b"%PDF-two", "pdf")  # same name -> (2)
            names = sorted(p.name for p in (Path(tmp) / "docs").rglob("*.pdf"))
            self.assertEqual(len(names), 2)
            self.assertTrue(any("(2)" in n for n in names))
            # year edited -> files move to the new year folder
            s.save("health_receipts", {"description": "Dentist", "tax_year": "2026"}, rid)
            self.assertTrue(all("/2026/" in str(p) for p in (Path(tmp) / "docs").rglob("*.pdf")))
            self.assertFalse(any((Path(tmp) / "docs").rglob("2025")))  # empty old folder removed
            att = s.attachments("health_receipts", rid)[0]
            self.assertEqual(s.attachment_bytes(att), b"%PDF-one")
            s.delete("health_receipts", rid)
            self.assertEqual(list((Path(tmp) / "docs").rglob("*.pdf")), [])
            self.assertEqual([p for p in (Path(tmp) / "docs").rglob("*")], [])  # no empty folders left

    def test_legacy_uploads_are_migrated(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = mk(tmp)
            rid = s.save("identity_documents", {"document": "Passport"})
            legacy = Path(tmp) / "photos" / "identity_documents" / str(rid) / "abc.jpg"
            legacy.parent.mkdir(parents=True)
            legacy.write_bytes(b"jpgdata")
            from contextlib import closing
            with closing(s._conn()) as c:
                c.execute("INSERT INTO attachments (module, record_id, filename, stored, caption, uploaded_at) VALUES (?,?,?,?,?,?)",
                          ("identity_documents", rid, "passport.jpg", f"identity_documents/{rid}/abc.jpg", "", "2026-11-01T10:00:00"))
                c.commit()
            att = s.attachments()[0]
            self.assertEqual(s.attachment_bytes(att), b"jpgdata")  # still readable before migrating
            self.assertEqual(s.refile_all(), 1)
            att = s.attachments()[0]
            self.assertTrue(att["stored"].startswith("Legal & Estate/IDs and certificates/Passport/"))
            self.assertEqual(s.attachment_bytes(att), b"jpgdata")
            self.assertFalse(legacy.exists())

    def test_traversal_in_db_value_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = mk(tmp)
            (Path(tmp) / "secret.txt").write_text("secret")
            self.assertIsNone(s.attachment_bytes({"stored": "../secret.txt"}))


if __name__ == "__main__":
    unittest.main()
