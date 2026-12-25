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
from decimal import Decimal, ROUND_HALF_UP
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
TAX_COLUMN = re.compile(
    r"\b(?:C|S|I|UT)\s*GST\b|\b(?:Central|State|Integrated)\s+Tax\b|"
    r"\b(?:GST|Tax)\s*(?:Amt|Amount)\b", re.I)
RATE = re.compile(r"%|\b(?:rt|rate|percent(?:age)?)\b", re.I)
AMOUNT = re.compile(r"\b(?:amt|amount)\b", re.I)
CENTRAL = r"\b(?:C\s*GST|Central\s+Tax)\b"
STATE = r"\b(?:(?:S|UT)\s*GST|State\s+Tax)\b"
INTEGRATED = r"\b(?:I\s*GST|Integrated\s+Tax)\b"


def has_tax_column(headers):
    return any(TAX_COLUMN.search(h) and (AMOUNT.search(h) or not RATE.search(h))
               for h in headers or [])


def component_rates(headers):
    rates = [h for h in headers if RATE.search(h)]
    return all(any(re.search(pattern, h, re.I) for h in rates) for pattern in (CENTRAL, STATE))


def igst_only(headers):
    """True when the table prints an IGST amount column and no CGST or SGST column."""
    return (any(re.search(INTEGRATED, h, re.I) and has_tax_column([h]) for h in headers)
            and not any(re.search(f"{CENTRAL}|{STATE}", h, re.I) for h in headers))


def split_only(headers):
    """True when the table prints a CGST or SGST amount column and no IGST column."""
    return (any(re.search(f"{CENTRAL}|{STATE}", h, re.I) and has_tax_column([h]) for h in headers)
            and not any(re.search(INTEGRATED, h, re.I) for h in headers))


SLABS = {Decimal(x) for x in ("0", "0.1", "0.25", "1.5", "3", "5", "6", "12", "18", "28", "40")}
CENT = Decimal("0.01")
MAX_DEPTH = 100
EMPTY = {"", "-", "null", "none"}


# Ungrouped, Western thousands or Indian lakh grouping.
NUMBER = re.compile(
    r"(?:Rs\.?|INR|₹)?\s*(-?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+|"
    r"[0-9]{1,2}(?:,[0-9]{2})+,[0-9]{3})(?:\.[0-9]+)?)", re.I)


def bounded_number(text):
    # Reserve precision for rate multiplication and conversion to paise.
    if sum(c.isdigit() for c in text) > 20 or "e" in text.lower():
        raise ValueError("number too large or exponential notation unsupported")
    return text


def num(value):
    if value is None:
        return None
    text = str(value).strip()
    negative = text.startswith("(") and text.endswith(")")
    match = NUMBER.fullmatch(text[1:-1].strip() if negative else text)
    if not match or (negative and match[1].startswith("-")):
        return None
    amount = Decimal(bounded_number(match[1].replace(",", "")))
    return -amount if negative else amount


def rate_num(value):
    return num(str(value).strip().removesuffix("%")) if value is not None else None


def money(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def mismatch(name, expected, received):
    expected, received = money(expected), money(received)
    return (f"{name} amount mismatch: expected {expected}, received {received}, "
            f"difference {abs(expected - received)}")


def verify(line, headers=()):
    issues = []
    hsn = str(line.get("hsn_sac") or "").strip()
    if not re.fullmatch(r"[0-9]{4}(?:[0-9]{2}){0,2}", hsn):
        issues.append("HSN/SAC not 4, 6 or 8 digits")
    taxable, rate = num(line.get("taxable_value")), rate_num(line.get("gst_rate"))
    amounts = [line.get(k) for k in ("cgst", "sgst", "igst")]
    cgst, sgst, igst = values = [num(v) for v in amounts]
    if any(v is None and str(raw or "").strip().lower() not in EMPTY for raw, v in zip(amounts, values)):
        issues.append("ambiguous tax amount")
    if any(v is not None and v < 0 for v in values):
        issues.append("negative tax amount")
    if taxable is None or taxable <= 0:
        issues.append("missing or invalid taxable value")
    split = bool(cgst and sgst and not igst)
    explicit = split and component_rates(headers)
    if rate not in SLABS and not (explicit and rate is not None and rate * 2 in SLABS):
        issues.append("GST rate not a valid slab or unsupported component rate")
    tax = None
    if not issues:
        full = money(taxable * rate / 100)
        half = money(taxable * rate / 200)
        present = [v for v in values if v]
        if rate == 0:
            if present:
                issues.append("tax printed on a zero-rated line")
            else:
                tax = Decimal(0)
        elif split and igst_only(headers):
            issues.append("row has CGST and SGST but the headers print only IGST")
        elif igst and split_only(headers):
            issues.append("row has IGST but the headers print only CGST or SGST")
        elif split and cgst == sgst:
            full_gap, half_gap = abs(cgst - full), abs(cgst - half)
            if rate in SLABS and half_gap <= CENT and half_gap <= full_gap:
                tax = cgst + sgst
            elif full_gap > CENT:
                if explicit:  # the printed rate could be the total or the component rate
                    issues.append("CGST and SGST amounts do not match taxable value and rate")
                else:
                    issues.append(mismatch("CGST and SGST component", half, cgst))
            elif explicit:
                tax = cgst + sgst  # the printed rate applies to each component
            else:
                issues.append("two full amounts require explicit CGST and SGST component rates")
        elif len(present) == 1 and abs(present[0] - full) <= CENT and (igst or igst_only(headers)):
            # The model sometimes files the only IGST figure under CGST or SGST.
            tax = present[0]
        elif not present:
            issues.append("no tax amount on a taxed line")
        elif split:
            issues.append(f"CGST and SGST amounts differ: {money(cgst)} and {money(sgst)}")
        elif len(present) > 1:
            issues.append("IGST appears together with CGST or SGST")
        elif igst or igst_only(headers):
            issues.append(mismatch("IGST", full, present[0]))
        else:
            issues.append("only one of CGST and SGST is present")
    return {"hsn_sac": hsn, "tax_paise": int(money(tax) * 100) if tax is not None else None,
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


def check_depth(value):
    level, depth = [value], 0
    while level := [v for v in level if isinstance(v, (dict, list))]:
        depth += 1
        if depth > MAX_DEPTH:
            raise ValueError("invoice JSON is too deeply nested")
        level = [child for v in level for child in (v.values() if isinstance(v, dict) else v)]


def check_invoice(raw):
    """Turn the model's raw JSON into verified items. Uses no labels."""
    try:
        parsed = json.loads(raw, parse_int=lambda t: int(bounded_number(t)),
                            parse_float=lambda t: float(bounded_number(t)))
        check_depth(parsed)
        lines, headers = parsed.get("line_items") or [], parsed.get("table_headers") or []
    except RecursionError as exc:
        raise ValueError("invoice JSON is too deeply nested") from exc
    except (json.JSONDecodeError, AttributeError):
        parsed, lines, headers = {}, [], []
    if not isinstance(lines, list):
        return []
    if not isinstance(headers, list) or not all(isinstance(h, str) for h in headers):
        return []
    items = []
    malformed = []
    for index, line in enumerate(lines, 1):
        if isinstance(line, dict):
            items.append(verify(line, headers))
        else:
            reason = f"row {index} must be an object"
            malformed.append(reason)
            items.append({"hsn_sac": "", "tax_paise": None, "raw": line, "issues": [reason]})

    def withhold(reason):
        for item in items:
            if item["tax_paise"] is not None:
                item["tax_paise"] = None
                item["issues"].append(reason)

    if malformed:
        withhold(malformed[0])
        return items

    # A dropped, merged or shifted row would pair an HSN with another row's tax, so the
    # lines must add up to the printed total: the taxable total, or (the model often reads
    # this instead) the grand total = taxable + tax, within Rs 1 of round-off.
    total = num(parsed.get("total_taxable_value")) if isinstance(parsed, dict) else None
    taxable = [num(i["raw"].get("taxable_value")) or Decimal(0) for i in items]
    rates = [rate_num(i["raw"].get("gst_rate")) or Decimal(0) for i in items]
    line_sum = sum(taxable)
    # Verified amounts include both components when the rate is per component.
    grand = line_sum + sum(Decimal(item["tax_paise"]) / 100 if item["tax_paise"] is not None
                           else t * r / 100 for item, t, r in zip(items, taxable, rates))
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
        try:
            items = check_invoice(raw)
        except ValueError as exc:  # one bad response must not lose the whole run
            print(name, "rejected:", exc, flush=True)
            items = []
        expected = [[item["hsn_sac"], int(money(sum(Decimal(str(item[k] or 0)) for k in
                                              ("cgst_amount", "sgst_amount", "igst_amount"))) * 100)]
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
