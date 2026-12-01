"""PDF import tests (need reportlab only to build sample PDFs; skipped if it is missing)."""
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import pdfimport as pi  # noqa: E402
from core.db import Store  # noqa: E402
from core.schema import load_schema  # noqa: E402

SCHEMA = load_schema(Path(__file__).resolve().parent.parent / "schema.yaml")

try:
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
except ImportError:  # pragma: no cover
    canvas = None


def make_pdf(lines):
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    y = 740
    for ln in lines:
        c.drawString(60, y, ln)
        y -= 18
    c.save()
    return buf.getvalue()


@unittest.skipIf(canvas is None, "reportlab not installed")
class PdfImportTests(unittest.TestCase):
    def test_insurance_declarations(self):
        text = pi.extract_text(make_pdf([
            "Acme Mutual Insurance", "Homeowners Policy Declarations", "Policy Number: HO-8841-2207",
            "Renewal Date: 03/01/2027", "Dwelling Coverage: $425,000", "All Other Perils Deductible: $2,500",
            "Total Premium: $1,874.50", "Claims: 800-555-0199"]))
        key, score = pi.detect_form(text)
        self.assertEqual(key, "insurance_policies")
        got = pi.suggest(SCHEMA["modules"][key], text, "ins.pdf")
        self.assertEqual(got["policy_no"], "2207")
        self.assertEqual(got["renewal_date"], "2027-03-01")
        self.assertEqual(got["premium"], 1874.5)
        self.assertEqual(got["deductible"], 2500.0)
        self.assertEqual(got["type"], "Home")
        self.assertEqual(got["carrier"], "Acme Mutual Insurance")
        self.assertEqual(got["claims_phone"], "800-555-0199")

    def test_mortgage_and_bank(self):
        text = pi.extract_text(make_pdf(["Harbor Home Loans", "Mortgage Statement", "Loan Number: 0099887766",
                                         "Interest Rate: 6.875%", "Escrow included", "Principal balance: $301,220.10",
                                         "Regular monthly payment: $2,615.43", "Maturity Date: 05/01/2054"]))
        self.assertEqual(pi.detect_form(text)[0], "mortgages")
        got = pi.suggest(SCHEMA["modules"]["mortgages"], text)
        self.assertEqual((got["loan_no"], got["interest_rate"], got["payment_amount"]), ("7766", 6.875, 2615.43))
        bank = pi.extract_text(make_pdf(["First Chesapeake Bank", "Checking Statement", "Statement period 10/01/2026",
                                         "Account Number: 123456784421", "Beginning balance $2,100.00",
                                         "Ending balance $3,250.12"]))
        self.assertEqual(pi.detect_form(bank)[0], "bank_accounts")
        got = pi.suggest(SCHEMA["modules"]["bank_accounts"], bank)
        self.assertEqual(got["last4"], "4421")
        self.assertNotIn("123456784421", str(got))

    def test_bad_files(self):
        for bad in (b"hello", b"%PDF-1.4 garbage"):
            with self.assertRaises(ValueError):
                pi.extract_text(bad)
        with self.assertRaises(ValueError):  # almost no text = scan
            pi.extract_text(make_pdf(["x"]))

    def test_pdf_attachment_stored_and_cascaded(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "g.db", SCHEMA)
            store.init()
            rid = store.save("insurance_policies", {"policy_name": "Home"})
            pdf = make_pdf(["Some statement text here for the test"])
            store.add_attachment("insurance_policies", rid, "p.pdf", pdf, "pdf")
            self.assertEqual(len(store.attachments("insurance_policies", rid, kind="pdf")), 1)
            self.assertEqual(store.attachments("insurance_policies", rid, kind="image"), [])
            store.delete("insurance_policies", rid)
            self.assertEqual(store.attachments(), [])


if __name__ == "__main__":
    unittest.main()
