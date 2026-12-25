"""Replay the 25 saved synthetic photo responses with the current checker."""
import json
from pathlib import Path

from score_table import score
from vlm_extract import check_invoice

RESULTS = Path(__file__).resolve().parent / "results/invoice-vlm-fresh-20261219/vlm/results.json"


def main():
    reports = json.loads(RESULTS.read_text(encoding="utf-8-sig"))
    for report in reports:
        items = check_invoice(report["raw_output"])
        report["items"] = items
        actual = [[item["hsn_sac"], item["tax_paise"]] for item in items]
        report["exact"] = actual == report["expected"]
    totals = score(reports)["totals"]
    print("{correct} correct, {wrong} wrong, {withheld} withheld, "
          "{exact}/{invoices} exact invoices".format(**totals))
    return int(bool(totals["wrong"]))


if __name__ == "__main__":
    raise SystemExit(main())
