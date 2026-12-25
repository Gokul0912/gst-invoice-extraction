"""Offline entry point for extracted invoice JSON."""
import argparse
import json
from decimal import DecimalException
from pathlib import Path

from vlm_extract import check_invoice

DEMO = {
    "table_headers": ["HSN", "Taxable", "GST %", "IGST"],
    "total_taxable_value": "300",
    "line_items": [
        {"hsn_sac": "1234", "taxable_value": "100", "gst_rate": "18", "igst": "18"},
        {"hsn_sac": "5678", "taxable_value": "200", "gst_rate": "18", "igst": "35"},
    ],
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", action="store_true", help="run a synthetic two-row example")
    source.add_argument("--input", type=Path, help="UTF-8 JSON invoice")
    args = parser.parse_args()
    try:
        raw = json.dumps(DEMO) if args.demo else args.input.read_text(encoding="utf-8-sig")
        rows = check_invoice(raw)
    except (OSError, ValueError, DecimalException) as exc:
        parser.error(str(exc))
    if not rows:
        parser.error("Expected an invoice object with nonempty line_items and a table_headers array")
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
