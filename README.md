# gst-invoice-extraction

Reading HSN/SAC codes and line-item GST amounts from Indian invoice scans and phone photos.

A wrong tax amount is worse than a missing one, so the extractor leaves out any line it can't verify instead of guessing. Results are counted as correct, wrong, or withheld.

All test invoices are synthetic, mostly from [InvoiceLM by Divya52](https://huggingface.co/datasets/Divya52/indian-gst-invoices) (CC BY 4.0). Accuracy on real scans hasn't been measured.

## Try the offline checker

With Python 3.10+ in a virtual environment, run these commands from the repository root.

```sh
python -m pip install .
gst-check --demo
python -m unittest -v
python replay.py
```

The demo accepts 1,800 paise on the first row. The second row reports 35 instead of 36, so the checker returns `null` for its tax and explains why in `issues`.

For your own extracted data, save this synthetic example as `invoice.json` and run `gst-check --input invoice.json`.

```json
{
  "table_headers": ["HSN", "Taxable", "GST %", "IGST"],
  "total_taxable_value": "100",
  "line_items": [
    {"hsn_sac": "1234", "taxable_value": "100", "gst_rate": "18", "igst": "18"}
  ]
}
```

The package checks JSON locally using the Python standard library. It echoes input rows, so keep the output private. Inspect each row even when the command succeeds. The checks use heuristics and cannot establish tax compliance or detect every OCR error. Image extraction requires the separate setup below.

The replay compares ordered HSN and tax pairs with labels for four stored synthetic examples. It calls only `verify` because these older responses omit headers and invoice totals. It cannot reproduce the full historical experiment below.

See [Contributing](CONTRIBUTING.md) for how to add synthetic cases.

## Approaches

**OCR + rules.** Run OCR (RapidOCR or Windows OCR), find the table columns, assemble rows, parse amounts and check the GST arithmetic. Photos get deskewed and perspective-corrected first. A second OCR engine has to agree on each HSN code.

**Local vision model.** Send the image to Qwen3.5-9B running locally through llama.cpp (2-bit GGUF, about 7 s per invoice on a 6 GB GPU). A checker that doesn't need labels keeps a line only if:

- tax = taxable value x rate,
- the invoice actually prints a per-line tax column, and
- the lines add up to the printed total.

## Historical results

| Method | Test set | Correct | Wrong | Withheld | Invoices fully correct |
|---|---|---:|---:|---:|---:|
| Vision model + checker | 25 new photos (classic, thermal, minimal, handwritten) | 45 | 0 | 44 | 14 / 25 |
| Vision model without the totals check | 40 invoices | more | 3 | | |
| OCR + rules, enhanced scans | 20 amounts | 16 | 0 | 4 | |
| OCR + rules, HSN re-check | 4 new photos | 4 | 0 | 5 | 1 / 4 |
| Qwen2.5-0.5B LoRA fine-tune | 24 structured examples | 24/24 valid JSON | | | 0 / 24 (rules: 24 / 24) |

The 25-photo run recorded no incorrect returned lines and withheld 44 lines. Thermal receipts that only print totals can't be checked line by line, so their lines are withheld.

## Files

| File | What it does |
|---|---|
| `vlm_extract.py` | sends images to the local vision model and runs the checker |
| `vlm_server.ps1` | starts the llama.cpp vision server |
| `table_parser.py` | finds headers and rows in OCR boxes, parses amounts, checks GST |
| `ocr_images.ps1` | Windows OCR on original, upscaled, enhanced or cropped images |
| `enhance_ocr.py` | deskew and contrast normalization |
| `photo_ocr.py` | page corner detection, perspective correction, RapidOCR |
| `hsn_retry.py` | re-reads disputed HSN cells from tight crops |
| `score_table.py` | scores output against labels |
| `invoices.py`, `hard_invoices.py` | generate synthetic test invoices |
| `finetune.py` | LoRA fine-tune and comparison with the rules |
| `synthetic-v1/`, `synthetic-v2/` | synthetic test sets |
| `results/` | every saved run and its scores |

## Running it

```powershell
pip install numpy opencv-python Pillow rapidocr-onnxruntime
powershell -NoProfile -ExecutionPolicy Bypass -File .\vlm_server.ps1
python -B vlm_extract.py --help
```

The vision model path needs a CUDA build of llama.cpp. The fine-tuning path needs `torch`, `transformers`, `peft` and `huggingface_hub`. Windows OCR needs Windows 10 or 11.

Code is MIT licensed. InvoiceLM is CC BY 4.0.

