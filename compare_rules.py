"""Compare the repaired rule with cached model predictions on the same invoices."""

import argparse
import json
from pathlib import Path

from invoices import repaired_rule


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("heldout", type=Path)
    parser.add_argument("model_results", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    cases = {record["id"]: record for record in
             map(json.loads, args.heldout.read_text(encoding="utf8").splitlines())}
    previous = json.loads(args.model_results.read_text(encoding="utf8"))
    rows = previous["rows"]
    ids = [row["base"]["id"] for row in rows]
    if len(ids) != len(set(ids)) or len(ids) != previous["summary"]["cases"]:
        raise ValueError("Unexpected saved prediction count or duplicate ID")

    summary = {"source_run": str(args.model_results), "cases": len(rows), "by_case": {}}
    for row in rows:
        record = cases[row["base"]["id"]]
        if (row["lora"]["id"] != record["id"] or row["expected"] != record["expected"]
                or row["case"] != record["case"]):
            raise ValueError(f"Cached predictions don't match invoice {record['id']}")
        values = repaired_rule(record["blocks"])
        row["repaired_rule"] = {"values": values, "exact": values == record["expected"]}
        counts = summary["by_case"].setdefault(record["case"], {
            "cases": 0, "rule_exact": 0, "repaired_rule_exact": 0, "base_exact": 0, "lora_exact": 0,
        })
        counts["cases"] += 1
        for method in ("rule", "repaired_rule", "base", "lora"):
            counts[f"{method}_exact"] += row[method]["exact"]
    for method in ("rule", "repaired_rule", "base", "lora"):
        key = f"{method}_exact"
        summary[key] = sum(counts[key] for counts in summary["by_case"].values())
    args.output.parent.mkdir(parents=True, exist_ok=False)
    args.output.write_text(json.dumps({"summary": summary, "rows": rows}, indent=2),
                           encoding="utf8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
