import json
import unittest
from vlm_extract import check_invoice
from gst_check import DEMO


class CheckInvoiceTests(unittest.TestCase):
    def check(self, **changes):
        return check_invoice(json.dumps({**DEMO, **changes}))

    def test_mixed_results(self):
        self.assertEqual([r["tax_paise"] for r in self.check()], [1800, None])

    def test_split(self):
        row = dict(DEMO["line_items"][0], igst=None, cgst=9, sgst=9)
        self.assertEqual(self.check(line_items=[row], total_taxable_value=100)[0]["tax_paise"], 1800)

    def test_invalid_hsn(self):
        row = dict(DEMO["line_items"][0], hsn_sac="123")
        self.assertIsNone(self.check(line_items=[row], total_taxable_value=100)[0]["tax_paise"])

    def test_total_mismatch(self):
        self.assertIsNone(self.check(total_taxable_value=500)[0]["tax_paise"])

    def test_rate_only(self):
        for header in ["CGST Rate", "IGST %", "SGST percentage"]:
            with self.subTest(header=header):
                self.assertIsNone(self.check(table_headers=[header])[0]["tax_paise"])

    def test_bad_shapes(self):
        self.assertEqual(self.check(line_items=42), [])
        self.assertEqual(self.check(table_headers=42), [])
        self.assertEqual(self.check(line_items=[*DEMO["line_items"], None]), [])
        self.assertEqual(check_invoice("invalid"), [])
