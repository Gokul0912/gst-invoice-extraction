"""Parse line-item tables from single-page Windows OCR word boxes."""

import argparse
import json
import re
from decimal import Decimal
from pathlib import Path
from statistics import median


HEADERS = {
    "hsn": re.compile(r"(?:HSN|SAC|HS[NW][I|]?SAC|HSN[$F]AC|H\*SAC)(?:[./]SAC)?", re.I),
    "description": re.compile(r"DESCRIPTION|PARTICULARS", re.I),
    "quantity": re.compile(r"QTY|QUANTITY", re.I),
    "unit": re.compile(r"UNIT", re.I),
    "unit_price": re.compile(r"RATE", re.I),
    "net": re.compile(r"TAXABLE|AXABLE", re.I),
    "gst_rate": re.compile(r"GST(?:[%*8]|'S|O/O)", re.I),
    "cgst": re.compile(r"CGST", re.I),
    "sgst": re.compile(r"SGST", re.I),
    "igst": re.compile(r"IGST", re.I),
}
AMOUNTS = ("unit_price", "net", "cgst", "sgst", "igst")
MONEY = re.compile(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{2})*,[0-9]{3}|[0-9]{1,3}(?:,[0-9]{3})+)\.[0-9]{2}")
FOOTER = re.compile(r"\b(?:T\s*AXABLE VALUE|GRAND TOTAL|ROUND OFF|AMOUNT IN WORDS)\b", re.I)
RIGHT_ALIGNED = {*AMOUNTS, "gst_rate"}


def center(word, axis, size):
    return word[axis] + word[size] / 2


def box_rows(words, tolerance):
    rows = []
    for word in sorted(words, key=lambda w: center(w, "y", "height")):
        y = center(word, "y", "height")
        if rows and y - rows[-1][0] <= tolerance:
            rows[-1][1].append(word)
        else:
            rows.append((y, [word]))
    return [(y, sorted(row, key=lambda w: w["x"])) for y, row in rows]


def header_columns(row, height):
    columns = {}
    edges = {}
    index = 0
    while index < len(row):
        word = row[index]
        label = word["text"].strip(":")
        edge = word["x"] + word["width"]
        if index + 1 < len(row):
            following = row[index + 1]
            joined = label + following["text"].strip(":")
            if following["x"] - edge <= height / 2 and joined.upper() in {
                "TAXABLE", "AXABLE", "UNIT", "GST%", "GST*",
            }:
                label = joined
                edge = following["x"] + following["width"]
                index += 1
        for field, pattern in HEADERS.items():
            if pattern.fullmatch(label):
                anchor = word
                if word["text"].upper() == "SAC" and index and row[index - 1]["text"].endswith("/"):
                    anchor = row[index - 1]
                columns.setdefault(field, center(anchor, "x", "width"))
                edges.setdefault(field, edge)
        index += 1
    return columns, edges


def parse(doc):
    words = [word for line in doc["lines"] for word in line["words"]]
    if not words:
        return {"columns": [], "issues": ["no OCR words"], "items": []}
    height = median(word["height"] for word in words)
    rows = box_rows(words, 1.1 * height)
    headers = [(y, *header_columns(row, height)) for y, row in rows]
    candidates = [(len(columns), y, columns, edges) for y, columns, edges in headers
                  if "hsn" in columns]
    if not candidates:
        return {"columns": [], "issues": ["no HSN/SAC table header"], "items": []}
    _, header_y, columns, edges = max(candidates, key=lambda candidate: (candidate[0], -candidate[1]))
    # A clipped leading I is only accepted when the invoice repeats IGST
    # explicitly below the line-item header.
    if not (columns.keys() & {"igst", "cgst", "sgst"}) and any(
        y > header_y and any(word["text"].upper() == "IGST" for word in row)
        for y, row in rows
    ):
        header_row = next(row for y, row in rows if y == header_y)
        clipped = [word for word in header_row if word["text"].upper() in {"'GST", "’GST"}
                   and word["x"] > columns.get("gst_rate", columns.get("net", float("inf")))]
        if len(clipped) == 1:
            word = clipped[0]
            columns["igst"] = center(word, "x", "width")
            edges["igst"] = word["x"] + word["width"]
    numeric = sorted((edges[field], field) for field in columns.keys() & RIGHT_ALIGNED)
    first_numeric_left = 2 * columns[numeric[0][1]] - numeric[0][0] if numeric else 0
    detected_taxes = set(columns) & {"cgst", "sgst", "igst"}
    tax_fields = ("igst",) if detected_taxes == {"igst"} else ("cgst", "sgst")
    issues = [f"undetected column: {field}" for field in tax_fields if field not in columns]
    items = []
    footer_y = min(
        (y for y, row in rows if y > header_y and FOOTER.search(" ".join(w["text"] for w in row))),
        default=float("inf"),
    )
    for y, row in rows:
        if not header_y < y < footer_y:
            continue
        cells = {}
        for word in row:
            x = center(word, "x", "width")
            field = min(columns, key=lambda key: abs(columns[key] - x))
            if numeric:
                right = word["x"] + word["width"]
                if right < first_numeric_left - height and field in RIGHT_ALIGNED:
                    continue
            if numeric and right >= first_numeric_left - height:
                field = next((key for edge, key in numeric if right <= edge + height / 2),
                             numeric[-1][1])
            cells.setdefault(field, []).append(word["text"])

        # Keep HSN-like cells even when OCR mangles their characters. Ignore
        # sections outside a conservative vertical gap from the line items.
        gap_limit = 5.5 if numeric else 3.5
        if y - (items[-1]["y"] if items else header_y) > gap_limit * height:
            break
        # With partial headers, words far from the HSN anchor must not merge
        # into the identifier or be assigned to an undetected tax column.
        hsn_boxes = [word for word in row
                     if abs(center(word, "x", "width") - columns["hsn"]) <= 2 * height]
        hsn_words = [word["text"] for word in hsn_boxes]
        numeric_words = sum(
            any(character.isdigit() for character in word["text"])
            for word in row if word["x"] > columns["hsn"]
        )
        if not hsn_words and numeric_words < 2:
            continue
        hsn = "".join(hsn_words)
        item_issues = []
        if not re.fullmatch(r"[0-9]{4}|[0-9]{6}|[0-9]{8}", hsn):
            item_issues.append(f"unreadable or missing HSN/SAC: {hsn or '(empty)'}")
        amounts = {}
        raw_amounts = {}
        for field in AMOUNTS:
            if field not in columns:
                continue
            raw = "".join(cells.get(field, []))
            raw_amounts[field] = raw
            if MONEY.fullmatch(raw):
                amounts[field] = int(Decimal(raw.replace(",", "")) * 100)
            else:
                item_issues.append(f"unreadable or missing {field}")

        total_tax = sum(amounts[field] for field in tax_fields) if all(
            field in amounts for field in tax_fields
        ) else None
        if total_tax is None:
            item_issues.append("tax withheld: required amounts or headers missing")
        rate = "".join(cells.get("gst_rate", [])).rstrip("%")
        quantity = "".join(cells.get("quantity", []))
        net_source = "printed" if "net" in amounts else None
        if ("net" not in amounts and "unit_price" in amounts
                and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", quantity)):
            candidate = Decimal(quantity) * amounts["unit_price"]
            if (candidate == candidate.to_integral_value() and total_tax is not None
                    and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", rate)
                    and abs(candidate * Decimal(rate) / 100 - total_tax) <= 1):
                amounts["net"] = int(candidate)
                net_source = "quantity_times_unit_price_checked_against_printed_tax"
                if "unreadable or missing net" in item_issues:
                    item_issues.remove("unreadable or missing net")
        if total_tax is not None:
            if "net" not in amounts or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", rate):
                item_issues.append("tax cannot be checked against taxable amount and rate")
                total_tax = None
            elif abs(Decimal(amounts["net"]) * Decimal(rate) / 100 - total_tax) > 1:
                item_issues.append("tax differs from taxable amount times rate")
                total_tax = None
        if not re.fullmatch(r"[0-9]{4}|[0-9]{6}|[0-9]{8}", hsn):
            total_tax = None
        items.append({"y": round(y, 1), "hsn_sac": hsn, "raw_amounts": raw_amounts,
                      "hsn_boxes": hsn_boxes,
                      "amounts_paise": amounts, "net_source": net_source,
                      "tax_paise": total_tax, "issues": item_issues})
    if not items:
        issues.append("no line-item rows detected")
    return {"columns": sorted(columns, key=columns.get), "issues": issues, "items": items}


def header_coverage(candidate):
    columns = set(candidate["columns"])
    tax = {"igst"} if "igst" in columns else {"cgst", "sgst"}
    return len(columns & (tax | {"hsn", "net", "gst_rate"})) - len(tax)


def verify_hsn_rows(report, verification, crop_prefix=None):
    """Require independent evidence for the same HSN at the same location."""
    words = [word for line in verification["lines"] for word in line["words"]]
    used = set()
    for index, item in enumerate(report["items"]):
        if item["tax_paise"] is None:
            continue
        boxes = item["hsn_boxes"]
        x0 = min(word["x"] for word in boxes)
        x1 = max(word["x"] + word["width"] for word in boxes)
        y = median(center(word, "y", "height") for word in boxes)
        height = median(word["height"] for word in boxes)
        nearby = [index for index, word in enumerate(words)
                  if x0 - height / 2 <= center(word, "x", "width") <= x1 + height / 2
                  and abs(center(word, "y", "height") - y) <= 0.65 * height]
        nearby.sort(key=lambda index: words[index]["x"])
        observed = "".join(words[index]["text"].strip() for index in nearby)
        if nearby and observed == item["hsn_sac"] and not used.intersection(nearby):
            used.update(nearby)
            item["hsn_verified"] = True
            continue
        # A crop retries missing or malformed evidence, never an explicit
        # conflicting code or evidence that already belongs to another row.
        disputed = not re.fullmatch(r"[0-9]{4}|[0-9]{6}|[0-9]{8}", observed)
        if disputed and not used.intersection(nearby):
            item["hsn_crop_needed"] = True
            crop = Path(f"{crop_prefix}.{index}.ocr.json") if crop_prefix is not None else None
            if crop is not None and crop.exists():
                evidence = json.loads(crop.read_text(encoding="utf-8-sig"))
                tokens = [word["text"].strip() for line in evidence["lines"] for word in line["words"]]
                item["hsn_crop_read"] = " ".join(tokens)
                if len(evidence["lines"]) == 1 and "".join(tokens) == item["hsn_sac"]:
                    used.update(nearby)
                    item["hsn_verified"] = True
                    item["hsn_verification"] = "cell_crop"
                    continue
        item["tax_paise"] = None
        item["issues"].append("HSN disagrees with independent OCR at this row")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path, help="Folder with paired OCR and label JSON files")
    parser.add_argument("output", type=Path)
    parser.add_argument("--skip-enhanced", action="store_true")
    parser.add_argument("--rapid", action="store_true", help="Consider RapidOCR photo retries")
    args = parser.parse_args()
    reports = []
    for path in sorted(args.input.glob("*.ocr.json")):
        if path.name.endswith((".upscaled.ocr.json", ".enhanced.ocr.json",
                               ".rapid.ocr.json", ".rectified.ocr.json", ".verify.ocr.json")):
            continue
        sample = path.name.removesuffix(".ocr.json")
        report = parse(json.loads(path.read_text(encoding="utf-8-sig")))
        report["ocr_pass"] = "original"
        retry = args.input / f"{sample}.upscaled.ocr.json"
        if retry.exists():
            alternate = parse(json.loads(retry.read_text(encoding="utf-8-sig")))
            if header_coverage(alternate) > header_coverage(report):
                report = {**alternate, "ocr_pass": "upscaled"}
        variants = [] if args.skip_enhanced else ["enhanced"]
        if args.rapid:
            variants += ["rapid", "rectified"]
        for variant in variants:
            retry = args.input / f"{sample}.{variant}.ocr.json"
            if not retry.exists():
                continue
            alternate = parse(json.loads(retry.read_text(encoding="utf-8-sig")))
            if variant in {"rapid", "rectified"}:
                verification = path if variant == "rapid" else (
                    args.input / f"{sample}.rectified.verify.ocr.json"
                )
                independent = (json.loads(verification.read_text(encoding="utf-8-sig"))
                               if verification.exists() else {"lines": []})
                verify_hsn_rows(alternate, independent, args.input / "hsn-retry" / f"{sample}.{variant}")
            if (header_coverage(alternate) >= header_coverage(report)
                    and sum(row["tax_paise"] is not None for row in alternate["items"])
                    > sum(row["tax_paise"] is not None for row in report["items"])):
                report = {**alternate, "ocr_pass": variant}
        metadata = json.loads((args.input / f"{sample}.json").read_text(encoding="utf-8-sig"))
        expected = [
            [item["hsn_sac"], int(sum(Decimal(str(item[k] or 0)) for k in
                                      ("cgst_amount", "sgst_amount", "igst_amount")) * 100)]
            for item in json.loads(metadata["label"])["line_items"]
        ]
        actual = [[item["hsn_sac"], item["tax_paise"]] for item in report["items"]]
        reports.append({"sample": sample, "level": metadata["level"], **report,
                        "expected": expected, "exact": actual == expected})
    if not reports:
        parser.error("no OCR files found")
    args.output.parent.mkdir(parents=True, exist_ok=False)
    args.output.write_text(json.dumps(reports, indent=2), encoding="utf8")
    for report in reports:
        print(report["sample"], report["columns"], report["issues"],
              [(row["hsn_sac"], row["tax_paise"], row["issues"]) for row in report["items"]],
              "exact:", report["exact"])


if __name__ == "__main__":
    main()
