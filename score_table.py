"""Score emitted HSN/tax pairs, including wrong and extra emissions."""

import argparse
import json
from collections import Counter
from pathlib import Path


def score(rows):
    totals = Counter()
    samples = []
    for row in rows:
        expected = Counter(map(tuple, row["expected"]))
        emitted = Counter((item["hsn_sac"], item["tax_paise"]) for item in row["items"]
                          if item["tax_paise"] is not None)
        matched = expected & emitted
        misses = Counter()
        extras = Counter()
        for (hsn, _), count in (expected - matched).items():
            misses[hsn] += count
        for (hsn, _), count in (emitted - matched).items():
            extras[hsn] += count
        wrong_on_known_hsn = sum((misses & extras).values())
        counts = Counter(correct=sum(matched.values()),
                         wrong=sum(extras.values()),
                         withheld=sum(misses.values()) - wrong_on_known_hsn,
                         extra=sum(extras.values()) - wrong_on_known_hsn,
                         exact=int(row["exact"]), invoices=1)
        totals.update(counts)
        samples.append({"sample": row["sample"], "pass": row["ocr_pass"], **counts})
    return {"totals": totals, "samples": samples}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("results", type=Path)
    parser.add_argument("--photos-only", action="store_true")
    args = parser.parse_args()
    rows = json.loads(args.results.read_text(encoding="utf8"))
    if args.photos_only:
        rows = [row for row in rows if row["level"] == "photo"]
    print(json.dumps(score(rows), indent=2))
