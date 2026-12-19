import argparse
import html
import json
import random
from pathlib import Path

LAYOUTS = {
    "standard": ("sku", "item", "net", "gst"),
    "tax-first": ("sku", "item", "gst", "net"),
    "description-first": ("item", "sku", "net", "gst"),
    "net-first": ("net", "item", "sku", "gst"),
}
ITEMS = ("Stainless mounting bracket", "Canvas storage pouch", "Nylon cable sleeve",
         "Reinforced packing tray", "Adjustable desk clamp", "Rubber spacer set")


def generate(output):
    output.mkdir(parents=True, exist_ok=False)
    rng = random.Random(4905)
    for split, layouts, count in (("train", tuple(LAYOUTS)[:2], 96),
                                  ("heldout", tuple(LAYOUTS)[2:], 24)):
        with (output / f"{split}.jsonl").open("w", encoding="utf8") as stream:
            for index in range(count):
                layout = layouts[index % len(layouts)]
                columns = LAYOUTS[layout]
                rows = [{"sku": f"P{rng.randrange(10000, 99999)}",
                         "item": rng.choice(ITEMS), "net": (net := 100 * rng.randrange(3, 90)),
                         "gst": net * rng.choice((5, 12, 18)) // 100}
                        for _ in range(rng.randint(3, 5))]
                # OCR blocks carry coordinates. A wrapped description can share
                # the tax block's vertical position and the order is unreliable.
                blocks = []
                invoice = f"{split.upper()}-{index:03d}"
                total = sum(row["net"] + row["gst"] for row in rows)
                for page in (1, 2):
                    cells = [(x, 0, key.upper()) for x, key in enumerate(columns)]
                    for i, row in enumerate(rows[:2] if page == 1 else rows[2:], 1):
                        for x, key in enumerate(columns):
                            value = str(row[key])
                            y = 3 * i
                            if key == "item":
                                start, end = value.rsplit(" ", 1)
                                cells.extend(((x, y, start), (x, y + 1, end)))
                            else:
                                cells.append((x, y + int(key == "gst"), value))
                    rng.shuffle(cells)
                    blocks.extend((page, x, y, value) for x, y, value in cells)
                record = {"id": invoice, "layout": layout, "blocks": blocks,
                          "expected": [[row["sku"], row["gst"]] for row in rows]}
                stream.write(json.dumps(record) + "\n")
                if index == 0:
                    pages = []
                    for page in (1, 2):
                        boxes = "".join(
                            f'<span style="left:{x * 24}%;top:{y * 19}px">'
                            f'{html.escape(value)}</span>'
                            for p, x, y, value in blocks if p == page
                        )
                        pages.append(f"<section><h2>Page {page}</h2>"
                                     f"<div>{boxes}</div></section>")
                    (output / f"{split}-sample.html").write_text(
                        "<!doctype html><meta charset=utf-8><title>Synthetic invoice</title>"
                        "<style>body{font:16px Arial;max-width:860px;margin:40px auto}"
                        "section{border:1px solid #ccc;padding:20px;margin:20px 0}"
                        "section div{position:relative;height:215px}span{position:absolute}"
                        "@media print{section{break-after:page}section:last-of-type{break-after:auto}}"
                        "</style><h1>GST-style invoice</h1>"
                        "<p>SYNTHETIC SAMPLE | NOT FOR PAYMENT OR TAX FILING</p>"
                        f"<p>Invoice {invoice} | Seller Demo Components | Buyer Demo Industries</p>"
                        + "".join(pages) + f"<p>Total including tax: INR {total:,}</p>",
                        encoding="utf8",
                    )


def rule(record):
    result = []
    for page in (1, 2):
        cells = {(x, y): value for p, x, y, value in record["blocks"] if p == page}
        columns = {value: x for (x, y), value in cells.items() if y == 0}
        keys = sorted((y, value) for (x, y), value in cells.items()
                      if x == columns["SKU"] and y > 0)
        taxes = sorted((y, value) for (x, y), value in cells.items()
                       if x == columns["GST"] and y > 0)
        for (sku_y, sku), (tax_y, tax) in zip(keys, taxes, strict=True):
            if abs(sku_y - tax_y) > 1:
                raise ValueError("Tax and SKU rows did not align")
            result.append([sku, int(tax)])
    return result


def repaired_rule(blocks):
    """Recover SKU/GST pairs from coordinates and visible OCR values."""
    result = []
    for page in sorted({block[0] for block in blocks}):
        cells = {(x, y): value for p, x, y, value in blocks if p == page}
        columns = {value: x for (x, y), value in cells.items() if y == 0}
        items = sorted((y, value) for (x, y), value in cells.items()
                       if x == columns["SKU"] and y > 0)
        if not items:
            raise ValueError(f"Page {page} has no SKU rows")
        taxes = sorted((y, value) for (x, y), value in cells.items()
                       if x == columns["GST"] and y > 0)
        amounts = [None] * len(items)
        for tax_y, text in taxes:
            values = [int(value) for value in text.split()]
            if tax_y < items[0][0] - 1:
                if not result or result[-1][1] is not None or len(values) != 1:
                    raise ValueError(f"Unmatched continuation on page {page}")
                result[-1][1] = values[0]
                continue
            matches = [i for i, (y, _) in enumerate(items) if abs(y - tax_y) <= 1]
            if len(matches) != 1:
                raise ValueError(f"Ambiguous tax row on page {page}, row {tax_y}")
            start = matches[0]
            end = start + len(values)
            if not values or end > len(items) or any(v is not None for v in amounts[start:end]):
                raise ValueError(f"Overlapping or invalid tax block on page {page}, row {tax_y}")
            amounts[start:end] = values
        if result and result[-1][1] is None:
            raise ValueError(f"Previous page has no matching continuation on page {page}")
        for (y, sku), amount in zip(items, amounts, strict=True):
            if amount is None:
                net = cells.get((columns.get("NET"), y))
                rate = cells.get((columns.get("GST_RATE"), y))
                if net is not None and rate is not None and rate.endswith("%"):
                    amount, remainder = divmod(int(net) * int(rate[:-1]), 100)
                    if remainder:
                        raise ValueError(f"Non-integral GST for {sku}")
            result.append([sku, amount])
    if not result or any(amount is None for _, amount in result):
        raise ValueError("Unresolved GST amount")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    generate(args.output)
    for split in ("train", "heldout"):
        records = [json.loads(line) for line in (args.output / f"{split}.jsonl").read_text().splitlines()]
        hits = sum(rule(record) == record["expected"] for record in records)
        print(f"{split}: row rule exact {hits}/{len(records)}")
