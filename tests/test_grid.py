"""Grid logic tests. Run with:  python -m unittest discover -s tests -v"""
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import grid  # noqa: E402
from core.db import Store  # noqa: E402
from core.schema import load_schema  # noqa: E402
from core.validate import validate_record  # noqa: E402

SCHEMA = load_schema(Path(__file__).resolve().parent.parent / "schema.yaml")
MOD = SCHEMA["modules"]["family_members"]
INS = SCHEMA["modules"]["insurance_policies"]


def seeded(tmp, module_key="family_members", rows=()):
    store = Store(Path(tmp) / "g.db", SCHEMA)
    store.init()
    mod = SCHEMA["modules"][module_key]
    for raw in rows:
        clean, errs = validate_record(mod, raw, apply_defaults=True)
        assert not errs, errs
        store.save(module_key, clean)
    return store


class GridTests(unittest.TestCase):
    def test_untouched_grid_means_no_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = seeded(tmp, "insurance_policies", [
                {"policy_name": "Home", "renewal_date": "2027-03-01", "premium": "1200.5", "type": "Home",
                 "last_reviewed": "2026-01-02", "notes": "x"},
                {"policy_name": "Auto"},
            ])
            records = store.list("insurance_policies")
            frame = grid.to_frame(INS, records)
            d = grid.diff(INS, records, frame)
            self.assertEqual((d["adds"], d["updates"], d["deletes"], d["errors"]), ([], [], [], []))
            self.assertEqual(d["unchanged"], 2)

    def test_edit_add_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = seeded(tmp, rows=[{"name": "Asha", "relationship": "Spouse"},
                                      {"name": "Ravi", "relationship": "Child"},
                                      {"name": "Meena", "relationship": "Parent"}])
            records = store.list("family_members")
            frame = grid.to_frame(MOD, records)
            frame.loc[0, "Phone"] = "410-555-0101"                      # edit a cell
            frame = frame.drop(index=2)                                  # delete Meena
            frame.loc[len(frame)] = [pd.NA] + [None] * (len(frame.columns) - 1)   # blank new row: ignored
            frame.loc[len(frame)] = [pd.NA] + [None] * (len(frame.columns) - 1)
            frame.loc[len(frame) - 1, "Name"] = "Kiran"                  # real new row
            frame.loc[len(frame) - 1, "Relationship"] = "Child"
            d = grid.diff(MOD, records, frame)
            self.assertEqual([c["name"] for c in d["adds"]], ["Kiran"])
            self.assertEqual(d["adds"][0]["status"], "Active")           # default applied to new rows
            self.assertEqual([(rid, c["phone"]) for rid, c in d["updates"]], [(1, "410-555-0101")])
            self.assertEqual(d["deletes"], [3])
            self.assertEqual(d["errors"], [])

            result = grid.apply(store, "family_members", d)
            self.assertEqual(result, {"added": 1, "updated": 1, "deleted": 1})
            names = [r["name"] for r in store.list("family_members")]
            self.assertEqual(sorted(names), ["Asha", "Kiran", "Ravi"])
            self.assertEqual(store.get("family_members", 1)["phone"], "410-555-0101")

    def test_errors_block_and_are_described(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = seeded(tmp, rows=[{"name": "Asha"}])
            records = store.list("family_members")
            frame = grid.to_frame(MOD, records)
            frame.loc[0, "Name"] = None                                  # required field cleared
            frame.loc[len(frame)] = [pd.NA] + [None] * (len(frame.columns) - 1)
            frame.loc[len(frame) - 1, "Phone"] = "123"                   # new row without a name
            frame.loc[len(frame) - 1, "Blood type"] = "Z+"               # not a dropdown value
            d = grid.diff(MOD, records, frame)
            text = " | ".join(d["errors"])
            self.assertIn("#1", text)
            self.assertIn("New row 1", text)
            self.assertIn("required", text)
            self.assertIn("not one of", text)

    def test_filtered_grid_never_deletes_hidden_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = seeded(tmp, rows=[{"name": "Asha"}, {"name": "Ravi"}])
            shown = store.list("family_members", "asha")
            frame = grid.to_frame(MOD, shown)
            d = grid.diff(MOD, shown, frame)
            self.assertEqual(d["deletes"], [])
            self.assertEqual(len(store.list("family_members")), 2)

    def test_grid_blocks_full_card_numbers(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = seeded(tmp, "bank_accounts", rows=[{"nickname": "Checking"}])
            mod = SCHEMA["modules"]["bank_accounts"]
            records = store.list("bank_accounts")
            frame = grid.to_frame(mod, records)
            frame.loc[0, "Account number (last 4)"] = "123456789"
            frame.loc[0, "Notes"] = "card 4111 1111 1111 1111"
            d = grid.diff(mod, records, frame)
            self.assertEqual(len(d["errors"]), 2)
            self.assertEqual(d["updates"], [])

    def test_types_in_frame(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = seeded(tmp, "mortgages", rows=[{"loan_name": "Main", "interest_rate": "6.875",
                                                    "rate_reset_date": "2031-01-01"}])
            mod = SCHEMA["modules"]["mortgages"]
            frame = grid.to_frame(mod, store.list("mortgages"), extras={"Link check": [""]})
            self.assertEqual(str(frame["Interest rate (%)"].dtype), "float64")
            self.assertTrue(str(frame["Rate reset or maturity date"].dtype).startswith("datetime64"))
            self.assertEqual(list(frame.columns[:2]), ["ID", "Loan name"])
            self.assertEqual(frame.columns[-1], "Link check")
            empty = grid.to_frame(mod, [])
            self.assertEqual(len(empty), 0)
            self.assertIn("Loan name", empty.columns)


if __name__ == "__main__":
    unittest.main()


class PhotoTests(unittest.TestCase):
    def _img(self, fmt="JPEG", size=(3000, 2000)):
        import io
        from PIL import Image
        b = io.BytesIO(); Image.new("RGB", size, (200, 30, 30)).save(b, fmt); return b.getvalue()

    def test_store_photos_roundtrip_and_cascade(self):
        from core.photos import process_image
        with tempfile.TemporaryDirectory() as tmp:
            store = seeded(tmp, "home_access", [{"item": "Main panel"}])
            data, ext = process_image(self._img())
            self.assertEqual(ext, "jpg")
            from PIL import Image; import io
            self.assertLessEqual(max(Image.open(io.BytesIO(data)).size), 2400)
            aid = store.add_attachment("home_access", 1, "../../evil.jpg", data, ext, "open door")
            att = store.attachments("home_access", 1)[0]
            self.assertEqual(att["filename"], "evil.jpg")
            self.assertEqual(store.attachment_bytes(att), data)
            self.assertGreater(len(store.photos_zip()), 100)
            store.delete("home_access", 1)
            self.assertEqual(store.attachments(), [])
            self.assertEqual(list(store.photo_dir.rglob("*.jpg")), [])

    def test_rejects_non_images(self):
        from core.photos import process_image
        for bad in (b"", b"not an image at all", b"<svg onload=alert(1)></svg>", b"%PDF-1.4 fake"):
            with self.assertRaises(ValueError):
                process_image(bad)

    def test_png_kept_and_path_traversal_blocked(self):
        from core.photos import process_image
        with tempfile.TemporaryDirectory() as tmp:
            store = seeded(tmp, "home_access", [{"item": "Gas"}])
            data, ext = process_image(self._img("PNG", (50, 50)))
            store.add_attachment("home_access", 1, "a.png", data, ext)
            att = store.attachments()[0]
            self.assertIsNone(store.attachment_bytes({**att, "stored": "../../home_records.db"}))
