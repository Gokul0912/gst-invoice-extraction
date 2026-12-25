"""Replay saved synthetic model responses without calling a model."""
import json
from pathlib import Path
from vlm_extract import verify

reports = json.loads(Path("results/invoice-vlm-fresh4-v2-20261219/results.json").read_text(encoding="utf-8-sig"))
exact = accepted = expected = 0
for report in reports:
    rows = [verify(row) for row in json.loads(report["raw_output"])["line_items"]]
    actual = [[row["hsn_sac"], row["tax_paise"]] for row in rows]
    exact += actual == report["expected"]
    accepted += sum(tax is not None for _, tax in actual)
    expected += len(report["expected"])
print(f"{exact}/{len(reports)} exact line sequences, {accepted} rows returned with tax, {expected} labeled rows")

