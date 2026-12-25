"""Read invoice images with a local vision model, then verify each line's GST arithmetic.

Lines whose tax does not match taxable value x GST rate (or whose HSN is malformed) are
withheld. Output rows match table_parser.py, so score_table.py scores them unchanged.
Labels are read only after extraction, for scoring.
"""

import argparse
import base64
import json
import re
import time
import urllib.request
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

PROMPT = """This is an Indian GST tax invoice. Read the line-item table.
Return only JSON: {"table_headers": ["...", ...], "total_taxable_value": "...", "line_items": [{"hsn_sac": "...",
"taxable_value": "...", "gst_rate": "...", "cgst": "...", "sgst": "...", "igst": "..."}]}
table_headers: the column headers of the line-item table, copied exactly as printed.
total_taxable_value: the invoice's printed total taxable value.
Copy every number exactly as printed (digits only, no currency symbol). Use null for a tax
column that is absent or empty for that line. One entry per line item, in printed order.
Do not include totals rows."""

# A per-line tax amount column must be printed for line tax to be trusted. "GST %" or
# "Rate" alone is a rate column, not an amount.
TAX_COLUMN = re.compile(r"\b(C|S|I|UT)\s*GST\b|TAX\s*(AMT|AMOUNT)|GST\s*(AMT|AMOUNT)", re.I)


def has_tax_column(headers):
    return any(TAX_COLUMN.search(str(h)) and not re.search(r"%|\b(?:rate|percent(?:age)?)\b", str(h), re.I) for h in headers or [])

SLABS = {Decimal(x) for x in ("0", "0.1", "0.25", "1.5", "3", "5", "6", "12", "18", "28", "40")}
CENT = Decimal("0.01")


def num(value):
    if value is None:
        return None
    text = re.sub(r"[^\d.\-]", "", str(value).replace(",", ""))
    if text in ("", ".", "-"):
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def money(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def verify(line):
    issues = []
    hsn = re.sub(r"\s", "", str(line.get("hsn_sac") or ""))
    if not re.fullmatch(r"\d{4}|\d{6}|\d{8}", hsn):
        issues.append("HSN/SAC not 4, 6 or 8 digits")
    taxable, rate = num(line.get("taxable_value")), num(line.get("gst_rate"))
    cgst, sgst, igst = (num(line.get(k)) for k in ("cgst", "sgst", "igst"))
    if not taxable or taxable <= 0:
        issues.append("no taxable value")
    if rate not in SLABS:
        issues.append("GST rate not a valid slab")
    tax = None
    if not issues:
        # The model sometimes files a tax figure under the wrong column or repeats the rate
        # there, so accept any reading whose total equals taxable x rate: one full-rate
        # figure (IGST) or two equal half-rate figures (CGST + SGST).
        full, half = money(taxable * rate / 100), money(taxable * rate / 200)
        present = [v for v in (cgst, sgst, igst) if v]
        if rate == 0 and not present:
            tax = Decimal(0)
        elif cgst and sgst and not igst and cgst == sgst and abs(cgst - full) <= CENT:
            tax = cgst + sgst  # GST% printed per component (CGST rate = SGST rate)
        elif (full_hits := [v for v in present if abs(v - full) <= CENT]):
            tax = full_hits[0]
        elif len(half_hits := [v for v in present if abs(v - half) <= CENT]) >= 2:
            tax = half_hits[0] + half_hits[1]
        else:
            issues.append("no tax figure matches taxable x rate")
    return {"hsn_sac": hsn, "tax_paise": int(tax * 100) if tax is not None else None,
            "raw": line, "issues": issues}


def ask(server, image, max_tokens):
    data = base64.b64encode(image.read_bytes()).decode()
    mime = "image/png" if image.suffix == ".png" else "image/jpeg"
    body = {"messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}},
                {"type": "text", "text": PROMPT}]}],
            "temperature": 0, "max_tokens": max_tokens,
            "response_format": {"type": "json_object"}}
    req = urllib.request.Request(f"{server}/v1/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as resp:
        return json.loads(resp.read())["choices"][0]["message"]["content"]


def check_invoice(raw):
    """Turn the model's raw JSON into verified items. Uses no labels."""
    try:
        parsed = json.loads(raw)
        lines, headers = parsed.get("line_items") or [], parsed.get("table_headers") or []
    except (json.JSONDecodeError, AttributeError):
        parsed, lines, headers = {}, [], []
    if not isinstance(lines, list) or not all(isinstance(line, dict) for line in lines):
        return []
    if not isinstance(headers, list) or not all(isinstance(h, str) for h in headers):
        return []
    items = [verify(line) for line in lines]

    def withhold(reason):
        for item in items:
            if item["tax_paise"] is not None:
                item["tax_paise"] = None
                item["issues"].append(reason)

    # A dropped, merged or shifted row would pair an HSN with another row's tax, so the
    # lines must add up to the printed total: the taxable total, or (the model often reads
    # this instead) the grand total = taxable + tax, within Rs 1 of round-off.
    total = num(parsed.get("total_taxable_value")) if isinstance(parsed, dict) else None
    taxable = [num(i["raw"].get("taxable_value")) or Decimal(0) for i in items]
    rates = [num(i["raw"].get("gst_rate")) or Decimal(0) for i in items]
    line_sum = sum(taxable)
    grand = sum(t * (1 + r / 100) for t, r in zip(taxable, rates))
    if total is None or not (abs(line_sum - total) <= CENT or abs(grand - total) <= 1):
        withhold("lines do not add up to the invoice total")
    if not has_tax_column(headers):
        withhold("no per-line tax column printed")
    return items


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("inputs", nargs="+", type=Path, help="Folders with sample-N.jpg/png + sample-N.json")
    ap.add_argument("output", type=Path, help="New results folder")
    ap.add_argument("--server", default="http://127.0.0.1:8089")
    ap.add_argument("--level", default="photo", help="Only this label level ('' for all)")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--max-tokens", type=int, default=1024)
    args = ap.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)

    samples = {}
    for folder in args.inputs:
        for label in sorted(folder.glob("sample-*.json")):
            if not re.fullmatch(r"sample-\d+\.json", label.name):
                continue
            meta = json.loads(label.read_text(encoding="utf-8-sig"))
            if args.level and meta["level"] != args.level:
                continue
            image = next((folder / f"{label.stem}{ext}" for ext in (".jpg", ".png")
                          if (folder / f"{label.stem}{ext}").exists()), None)
            if image and label.stem not in samples:
                samples[label.stem] = (image, meta)
    names = sorted(samples, key=lambda s: int(s.split("-")[1]))
    if args.limit:
        names = names[:args.limit]

    reports = []
    for name in names:
        image, meta = samples[name]
        start = time.time()
        raw = ask(args.server, image, args.max_tokens)
        seconds = round(time.time() - start, 1)
        items = check_invoice(raw)
        expected = [[item["hsn_sac"], int(sum(Decimal(str(item[k] or 0)) for k in
                                              ("cgst_amount", "sgst_amount", "igst_amount")) * 100)]
                    for item in json.loads(meta["label"])["line_items"]]
        actual = [[item["hsn_sac"], item["tax_paise"]] for item in items]
        reports.append({"sample": name, "level": meta["level"], "image": str(image),
                        "ocr_pass": "vlm", "seconds": seconds, "raw_output": raw,
                        "items": items, "expected": expected, "exact": actual == expected})
        print(name, f"{seconds}s", [(i["hsn_sac"], i["tax_paise"], i["issues"]) for i in items],
              "expected:", expected, "exact:", actual == expected, flush=True)
    (args.output / "results.json").write_text(json.dumps(reports, indent=2), encoding="utf8")


if __name__ == "__main__":
    main()
