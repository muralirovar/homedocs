import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.db import Store  # noqa: E402
from core.schema import load_schema  # noqa: E402
from core.search import search, tokens  # noqa: E402

SCHEMA = load_schema(Path(__file__).resolve().parent.parent / "schema.yaml")


def pdf(lines):
    from reportlab.pdfgen import canvas
    b = io.BytesIO(); c = canvas.Canvas(b); y = 800
    for ln in lines:
        c.drawString(40, y, ln); y -= 16
    c.save()
    return b.getvalue()


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.s = Store(Path(self.tmp.name) / "x.db", SCHEMA)
        self.s.init()
        self.p = self.s.save("insurance_policies", {"policy_name": "Acme Home", "carrier": "Acme Mutual", "policy_no": "2207",
                                                     "renewal_date": "2027-03-01", "notes": "umbrella rider pending"})
        self.s.save("vehicles", {"vehicle": "Honda CR-V", "plate": "ABC1234"})
        self.s.save("family_members", {"name": "Asha", "relationship": "Spouse"})

    def tearDown(self):
        self.tmp.cleanup()

    def test_records_any_field_and_and_logic(self):
        r = search(self.s, SCHEMA, "umbrella acme")["records"]
        self.assertEqual([x["title"] for x in r], ["Acme Home"])
        self.assertIn("Notes", r[0]["snippet"])
        self.assertEqual(search(self.s, SCHEMA, "acme honda")["records"], [])
        self.assertEqual([x["title"] for x in search(self.s, SCHEMA, "abc1234")["records"]], ["Honda CR-V"])
        self.assertEqual([x["title"] for x in search(self.s, SCHEMA, "2027-03")["records"]], ["Acme Home"])
        self.assertEqual(search(self.s, SCHEMA, "   "), {"records": [], "files": []})

    def test_section_filter(self):
        self.assertEqual(search(self.s, SCHEMA, "acme", section="Vehicles")["records"], [])
        self.assertEqual(len(search(self.s, SCHEMA, "acme", section="Insurance")["records"]), 1)

    def test_title_match_ranks_first(self):
        self.s.save("insurance_policies", {"policy_name": "Other", "notes": "acme mentioned here"})
        r = search(self.s, SCHEMA, "acme")["records"]
        self.assertEqual(r[0]["title"], "Acme Home")

    def test_documents_by_name_and_text(self):
        try:
            import reportlab  # noqa: F401
        except ImportError:
            self.skipTest("reportlab missing")
        data = pdf(["Homeowners declarations page for the covered dwelling at 12 Main Street", "Wind and hail deductible 2,500"])
        self.s.add_attachment("insurance_policies", self.p, "declarations.pdf", data, "pdf")
        self.s.add_attachment("insurance_policies", self.p, "front.jpg", b"jpg", "jpg", caption="Card front")
        hit = search(self.s, SCHEMA, "hail deductible")["files"]
        self.assertEqual(len(hit), 1)
        self.assertIn("hail", hit[0]["snippet"].lower())
        self.assertEqual(len(search(self.s, SCHEMA, "card front")["files"]), 1)  # caption
        self.assertEqual(len(search(self.s, SCHEMA, "insurance 2027")["files"]), 2)  # folder path has the year
        self.assertEqual(search(self.s, SCHEMA, "nonexistentword")["files"], [])

    def test_old_pdfs_get_indexed(self):
        try:
            import reportlab  # noqa: F401
        except ImportError:
            self.skipTest("reportlab missing")
        from contextlib import closing
        data = pdf(["Lender payoff letter for the auto loan, reference zebra"])
        att = self.s.add_attachment("insurance_policies", self.p, "old.pdf", data, "pdf")
        with closing(self.s._conn()) as c:
            c.execute("UPDATE attachments SET content = NULL WHERE id = ?", (att,)); c.commit()
        self.assertEqual(search(self.s, SCHEMA, "zebra")["files"], [])
        self.assertEqual(self.s.index_documents(), 1)
        self.assertEqual(len(search(self.s, SCHEMA, "zebra")["files"]), 1)


if __name__ == "__main__":
    unittest.main()
