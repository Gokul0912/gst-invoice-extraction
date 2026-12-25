# gst-invoice-extraction

Reading HSN/SAC codes and line-item GST amounts from Indian invoice scans and phone photos.

A wrong tax amount is worse than a missing one, so the extractor leaves out any line it can't verify instead of guessing. Results are counted as correct, wrong, or withheld.

All test invoices are synthetic, mostly from [InvoiceLM by Divya52](https://huggingface.co/datasets/Divya52/indian-gst-invoices) (CC BY 4.0). Accuracy on real scans hasn't been measured.

## Try the offline checker

With Python 3.10+ in a virtual environment, install it from [PyPI](https://pypi.org/project/gst-invoice-extraction/).

```sh
python -m pip install gst-invoice-extraction
gst-check --demo
```

To run the tests and the replay, clone this repository and run these commands from its root.

```sh
python -m pip install .
python -m unittest -v
python replay.py
```

The demo accepts 1,800 paise on the first row. The second row reports 35 instead of 36, so the checker returns `null` for its tax and shows the expected amount, received amount and difference in `issues`.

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

Known limits:

- HSN/SAC codes are checked for length only, not against the official list.
- Two swapped HSN codes can't be detected if the amounts are right.
- When CGST and SGST each equal the full tax, the line is withheld unless the headers print a separate rate for each.
- Credit notes and other negative amounts are withheld.

`python replay.py` runs the full checker on 25 saved synthetic photo responses. See [Results](#results).

See [Contributing](CONTRIBUTING.md) for how to add synthetic cases.

## Approaches

**OCR + rules.** Run OCR (RapidOCR or Windows OCR), find the table columns, assemble rows, parse amounts and check the GST arithmetic. Photos get deskewed and perspective-corrected first. A second OCR engine has to agree on each HSN code.

**Local vision model.** Send the image to Qwen3.5-9B running locally through llama.cpp (2-bit GGUF, about 10 s per photo on a 6 GB GPU in the saved 25-photo run). A checker that doesn't need labels keeps a line only if:

- tax = taxable value x rate,
- the invoice actually prints a per-line tax column, and
- the lines add up to the printed total.

## Results

Every image in these runs is synthetic. They are small samples and say nothing about accuracy on real invoices.

### Vision model + checker

| Run | Checker | Correct | Wrong | Withheld | Invoices fully correct |
|---|---|---:|---:|---:|---:|
| First 25 photos | before the header and totals checks | 52 | **4** | 34 | 13 / 25 |
| 40 photos (those 25 plus 15 older ones) | header check, no totals check | 100 | **3** | 42 | 25 / 40 |
| 25 new photos, held out | v0.1.0 | 45 | 0 | 44 | 14 / 25 |
| The same 25 photos, saved responses | v0.1.1 | 48 | 0 | 41 | 15 / 25 |

The errors in the first two runs are why the header and totals checks exist. The 25 new photos were held out for v0.1.0. They informed the v0.1.1 fixes, so the last row is a regression check and not a new held-out result. Zero wrong lines in a sample this small doesn't show that the true error rate is zero.

About half of the withheld lines come from thermal receipts that print only totals and can't be checked line by line. The rest failed an arithmetic, HSN or totals check.

`python replay.py` reproduces the last row from the saved model responses, without a GPU. It tests the checker, not image reading: getting new responses needs the model setup below.

### OCR + rules

| Run | Correct | Wrong | Withheld | Invoices fully correct |
|---|---:|---:|---:|---:|
| Enhanced images: 3 scans | 16 | 0 | 4 | 2 / 3 |
| Enhanced images: 3 photos | 1 | 0 | 10 | 0 / 3 |
| Perspective-corrected: 4 photos | 3 | **2** | 16 | 0 / 4 |
| With HSN re-check: 4 new photos | 4 | 0 | 5 | 1 / 4 |

OCR and rules worked on some scans and poorly on photos.

### Fine-tuning

A Qwen2.5-0.5B LoRA returned valid JSON on 24 of 24 structured examples and the right answer on none. The original row rule solved 6 of 24. A rule repaired to handle those synthetic layouts solved 24 of 24.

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
powershell -NoProfile -ExecutionPolicy Bypass -File .\vlm_server.ps1 -ServerPath C:\path\to\llama-server.exe -ModelPath C:\path\to\model.gguf -ProjectorPath C:\path\to\mmproj.gguf
python -B vlm_extract.py --help
```

The vision model path needs a CUDA build of llama.cpp. The fine-tuning path needs `torch`, `transformers`, `peft` and `huggingface_hub`. Windows OCR needs Windows 10 or 11.

`vlm_extract.py` sends each full invoice image to the address in `--server`, which defaults to your own machine. Its `results.json` contains the extracted invoice data. Don't point it at a server you don't trust, and don't commit results from real invoices.

## License

Code is MIT licensed. Sample images and labels in `results/` come from [InvoiceLM by Divya52](https://huggingface.co/datasets/Divya52/indian-gst-invoices), licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Files ending in `.enhanced.png` (deskewed, contrast adjusted) and `.rectified.png` (perspective corrected), and the crops in `hsn-retry/`, are modified versions.

