import json
import re
import sys
from decimal import Decimal
from pathlib import Path

from invoices import repaired_rule


folder = Path(sys.argv[1])
rows = []
for path in sorted(folder.glob("*.ocr.json")):
    doc = json.loads(path.read_text(encoding="utf-8-sig"))
    words = {w["text"].upper().strip(":") for line in doc["lines"] for w in line["words"]}
    missing = sorted({"SKU", "GST"} - words)
    rows.append({"sample": path.name, "ocr_lines": len(doc["lines"]),
                 "missing_literal_schema_headers": missing,
                 "schema_ready": not missing})

# Diagnostic only: human selects the clean scan's three line items and
# maps its printed HSN and split tax columns to the rule's input schema.
raw = json.loads((folder / "sample-3.ocr.json").read_text(encoding="utf-8-sig"))
lines = [line["text"] for line in raw["lines"]]
hsn_start = lines.index("HSN/SAC") + 1
hsn = lines[hsn_start:hsn_start + 3]
tax_columns = []
for name in ("CGST", "SGST"):
    for i, line in enumerate(lines):
        values = lines[i + 1:i + 4]
        if line == name and len(values) == 3 and all(
            re.fullmatch(r"[0-9,]+\.\d{2}", value) for value in values
        ):
            tax_columns.append([Decimal(value.replace(",", "")) for value in values])
            break
blocks = [(1, 0, 0, "SKU"), (1, 1, 0, "GST")]
for i, (key, cgst, sgst) in enumerate(zip(hsn, *tax_columns, strict=True), start=1):
    blocks.extend([(1, 0, 3 * i, key), (1, 1, 3 * i, str(int((cgst + sgst) * 100)))])
label = json.loads((folder / "sample-3.json").read_text(encoding="utf-8-sig"))
expected = [
    [item["hsn_sac"], int(sum(Decimal(str(item[name])) for name in
                              ("cgst_amount", "sgst_amount")) * 100)]
    for item in json.loads(label["label"])["line_items"]
]
actual = repaired_rule(blocks)
result = {
    "source": "https://huggingface.co/datasets/Divya52/indian-gst-invoices",
    "license": "CC BY 4.0",
    "author": "Divya52 / InvoiceLM",
    "synthetic": True,
    "samples": rows,
    "manual_schema_mapping": {"sample": "sample-3", "unit": "paise", "actual": actual,
                              "expected": expected, "exact": actual == expected},
}
(folder / "diagnostic.json").write_text(json.dumps(result, indent=2), encoding="utf8")
print(json.dumps(result, indent=2))
