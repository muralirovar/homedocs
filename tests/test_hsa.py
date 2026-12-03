import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.hsa import summarize  # noqa: E402
from core.photos import process_document  # noqa: E402


class HsaTests(unittest.TestCase):
    def test_summary(self):
        rows = [
            {"id": 1, "account": "HSA", "tax_year": "2026", "amount": 100.0, "reimbursed": "Yes", "service_date": "2026-01-02"},
            {"id": 2, "account": "HSA", "tax_year": "2026", "amount": 50.5, "reimbursed": "Save for later", "service_date": "2026-02-02"},
            {"id": 3, "account": "HSA", "tax_year": "2025", "amount": None, "reimbursed": "No", "service_date": None},
        ]
        s = summarize(rows, {1, 2}, "2026")
        self.assertEqual((s["count"], s["total"], s["reimbursed"], s["unreimbursed"]), (2, 150.5, 100.0, 50.5))
        self.assertEqual(s["needs_details"], [])
        s = summarize(rows, {1}, None)
        self.assertEqual(s["needs_details"], [3])
        self.assertEqual(sorted(s["no_receipt"]), [2, 3])
        self.assertEqual(len(s["table"]), 2)

    def test_documents(self):
        from PIL import Image
        b = io.BytesIO(); Image.new("RGB", (40, 40), "white").save(b, "PNG")
        self.assertEqual(process_document(b.getvalue())[1], "jpg")
        try:
            from reportlab.pdfgen import canvas
        except ImportError:
            return
        p = io.BytesIO(); c = canvas.Canvas(p); c.drawString(10, 10, "x"); c.save()
        data, ext = process_document(p.getvalue())
        self.assertEqual((ext, data), ("pdf", p.getvalue()))
        for bad in (b"%PDF-1.4 junk", b"plain text"):
            with self.assertRaises(ValueError):
                process_document(bad)


if __name__ == "__main__":
    unittest.main()
