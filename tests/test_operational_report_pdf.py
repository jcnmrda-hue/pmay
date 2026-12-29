from __future__ import annotations

import unittest
from io import BytesIO
from pathlib import Path

from pypdf import PdfReader

from operational_report_pdf import build_taluka_operational_pdf


class OperationalReportPdfTests(unittest.TestCase):
    def test_bundled_operational_pdf_is_valid_and_has_no_grand_total(self):
        db = Path(__file__).resolve().parents[1] / "data" / "pmay_integrated.db"
        payload = build_taluka_operational_pdf(db)
        self.assertTrue(payload.startswith(b"%PDF-"))
        reader = PdfReader(BytesIO(payload))
        self.assertGreaterEqual(len(reader.pages), 1)
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
        self.assertIn("Taluka-wise Operational Follow-up Report", text)
        self.assertIn("Geo-tag", text)
        self.assertIn("Payment", text)
        self.assertIn("NOC", text)
        self.assertIn("MOUDA", text)
        self.assertIn("HINGNA", text)
        self.assertNotIn("PDF GRAND TOTAL", text)
        self.assertNotIn("Grand Total", text)
        self.assertNotIn("Aadhaar", text)
        self.assertNotIn("Mobile Number", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
