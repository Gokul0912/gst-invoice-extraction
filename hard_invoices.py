"""Create harder OCR fixtures from the clean synthetic invoices."""

import argparse
import json
from collections import Counter
from pathlib import Path

from invoices import rule


CASES = ("clean", "merged_rows", "missing_cell", "split_page")


def corrupt(record, case):
    blocks = [tuple(block) for block in record["blocks"]]
    tax_column = next(x for p, x, y, value in blocks if p == 1 and y == 0 and value == "GST")
    first, second = sorted(block for block in blocks
                           if block[0] == 1 and block[1] == tax_column and block[2] > 0)
    if case == "merged_rows":
        blocks.remove(first)
        blocks.remove(second)
        blocks.append((*first[:3], f"{first[3]} {second[3]}"))
    elif case == "missing_cell":
        net_column = next(x for p, x, y, value in blocks if p == 1 and y == 0 and value == "NET")
        # Keep the tax recoverable from a visible rate and the row's net amount.
        net = next(int(value) for p, x, y, value in blocks
                   if p == 1 and x == net_column and y == first[2] - 1)
        rate, remainder = divmod(int(first[3]) * 100, net)
        assert remainder == 0
        blocks.remove(first)
        blocks.extend(((1, 4, 0, "GST_RATE"), (1, 4, first[2] - 1, f"{rate}%")))
    elif case == "split_page":
        blocks.remove(second)
        # The previous page's last item continues above the first SKU on page 2.
        blocks.append((2, tax_column, 1, second[3]))
    return {**record, "case": case, "blocks": blocks}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    for split in ("train", "heldout"):
        totals = Counter()
        hits = Counter()
        with (args.source / f"{split}.jsonl").open(encoding="utf8") as source, (
            args.output / f"{split}.jsonl"
        ).open("w", encoding="utf8") as output:
            for index, line in enumerate(source):
                # Both column orders appear for every case type.
                case = CASES[index // 2 % len(CASES)]
                record = corrupt(json.loads(line), case)
                totals[case] += 1
                try:
                    hits[case] += rule(record) == record["expected"]
                except ValueError:
                    pass
                output.write(json.dumps(record) + "\n")
        for case in CASES:
            print(f"{split} {case}: row rule exact {hits[case]}/{totals[case]}")


if __name__ == "__main__":
    main()
