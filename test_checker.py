import json
import subprocess
import sys
import tempfile
from decimal import Decimal
from pathlib import Path
import unittest
from vlm_extract import MAX_DEPTH, check_invoice, money, num, verify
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
        self.assertEqual(check_invoice("invalid"), [])

    def test_malformed_row(self):
        rows = self.check(line_items=[DEMO["line_items"][0], None], total_taxable_value=100)
        self.assertEqual([r["tax_paise"] for r in rows], [None, None])
        for row in rows:
            self.assertIn("row 2", " ".join(row["issues"]))

    def test_headers(self):
        for header in ["Central Tax", "State Tax", "Integrated Tax", "IGST Rate & Amount"]:
            with self.subTest(header=header):
                self.assertEqual(self.check(table_headers=[header])[0]["tax_paise"], 1800)
        self.assertIsNone(self.check(table_headers=["CGST Rt"])[0]["tax_paise"])

    def test_component_rates(self):
        headers = ["CGST %", "SGST %", "CGST Amount", "SGST Amount"]
        for rate in [9, 2.5, 14, 18]:
            with self.subTest(rate=rate):
                row = dict(DEMO["line_items"][0], gst_rate=rate, cgst=rate, sgst=rate, igst=None)
                result = self.check(line_items=[row], total_taxable_value=100 + 2 * rate,
                                    table_headers=headers)
                self.assertEqual(result[0]["tax_paise"], rate * 200)
        for headers in [[], ["CGST", "SGST"], ["CGST %", "SGST"]]:
            with self.subTest(headers=headers):
                result = verify(row, headers)
                self.assertIsNone(result["tax_paise"])
                self.assertIn("component", " ".join(result["issues"]))

    def test_double_tax_without_headers(self):
        row = dict(DEMO["line_items"][0], cgst=18, sgst=18, igst=None)
        self.assertIsNone(verify(row)["tax_paise"])

    def test_conflicts(self):
        for c, s, i in [(18, 7, None), (9, 9.01, None), (9, 9, 18), ("?", None, 18)]:
            with self.subTest(c=c, s=s, i=i):
                row = dict(DEMO["line_items"][0], cgst=c, sgst=s, igst=i)
                self.assertIsNone(verify(row)["tax_paise"])

    def test_numbers(self):
        for raw, expected in [("(100)", -100), ("Rs. 100", 100), ("Rs. 1,000.00", 1000),
                              ("1 00", None), ("1,00", None), ("1x00", None)]:
            with self.subTest(raw=raw):
                self.assertEqual(num(raw), expected)

    def test_ascii_hsn(self):
        self.assertIsNone(verify(dict(DEMO["line_items"][0], hsn_sac="１２３４"))["tax_paise"])

    def test_limits(self):
        for raw, message in [(json.dumps(dict(DEMO, total_taxable_value="9" * 100)), "too large"),
                             ("[" * 5000 + "]" * 5000, "nested"),
                             ("9" * 5000, "too large")]:
            with self.subTest(message=message, api="library"):
                with self.assertRaisesRegex(ValueError, message):
                    check_invoice(raw)
            with self.subTest(message=message, api="cli"), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "invoice.json"
                path.write_text(raw)
                proc = subprocess.run([sys.executable, "-m", "gst_check", "--input", str(path)],
                                      capture_output=True, text=True)
                self.assertEqual(proc.returncode, 2)
                self.assertIn(message, proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)

    def test_nesting_limit_is_fixed(self):
        # Python's own recursion limit differs by version and platform.
        def nested(depth):
            return json.loads("[" * depth + "]" * depth)
        self.assertEqual(self.check(notes=nested(MAX_DEPTH - 1))[0]["tax_paise"], 1800)
        with self.assertRaisesRegex(ValueError, "nested"):
            self.check(notes=nested(MAX_DEPTH))

    def test_rounding(self):
        self.assertEqual(money(Decimal("1.005")), Decimal("1.01"))
        self.assertEqual(verify(dict(DEMO["line_items"][0], igst="18.005"))["tax_paise"], 1801)

    def test_invalid_slabs(self):
        for rate in [7, 9, 2.5, 14]:
            row = dict(DEMO["line_items"][0], gst_rate=rate, igst=rate)
            self.assertIsNone(verify(row)["tax_paise"])

    def test_grand_total(self):
        self.assertEqual(self.check(total_taxable_value=354)[0]["tax_paise"], 1800)

    def test_small_split(self):
        row = dict(DEMO["line_items"][0], taxable_value="0.11", cgst="0.01", sgst="0.01", igst=None)
        self.assertEqual(verify(row)["tax_paise"], 2)

    def test_negative_tax(self):
        row = dict(DEMO["line_items"][0], taxable_value="0.01", igst="(0.01)")
        self.assertIsNone(verify(row)["tax_paise"])

    def test_strict_hsn(self):
        self.assertIsNone(verify(dict(DEMO["line_items"][0], hsn_sac="12 34"))["tax_paise"])

    def test_rate_suffix(self):
        self.assertEqual(verify(dict(DEMO["line_items"][0], gst_rate="18%"))["tax_paise"], 1800)

    def test_misfiled_igst(self):
        # An IGST-only table fixes the meaning of a lone figure in the wrong JSON field.
        row = dict(DEMO["line_items"][0], cgst=18, sgst=None, igst=None)
        self.assertEqual(verify(row, ["GST %", "IGST"])["tax_paise"], 1800)
        for headers in [(), ["CGST", "SGST"], ["CGST", "SGST", "IGST"], ["IGST %"]]:
            with self.subTest(headers=headers):
                self.assertIsNone(verify(row, headers)["tax_paise"])

    def test_empty_cell_markers(self):
        for empty in ["null", "-", " "]:
            with self.subTest(empty=empty):
                row = dict(DEMO["line_items"][0], cgst=empty, sgst=empty)
                self.assertEqual(verify(row)["tax_paise"], 1800)

    def test_zero_rate(self):
        row = dict(DEMO["line_items"][0], gst_rate=0, igst=None)
        self.assertEqual(verify(row)["tax_paise"], 0)
        self.assertIsNone(verify(dict(row, igst="0.01"))["tax_paise"])

    def test_input_rows_are_echoed_unchanged(self):
        row = dict(DEMO["line_items"][0], taxable_value=100.5, igst=18.09)
        result = self.check(line_items=[row], total_taxable_value=100.5)[0]
        self.assertEqual((result["tax_paise"], result["raw"]), (1809, row))

    def test_replay_has_no_wrong_lines(self):
        path = Path(__file__).with_name("replay.py")
        if not path.exists():
            self.skipTest("saved results are only in the source checkout")
        proc = subprocess.run([sys.executable, str(path)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn(" 0 wrong", proc.stdout)
