# gst-invoice-extraction

Reading HSN/SAC codes and line-item GST amounts from Indian invoice scans and phone photos.

A wrong tax amount is worse than a missing one, so the extractor leaves out any line it can't verify instead of guessing. Results are counted as correct, wrong, or withheld.

All test invoices are synthetic, mostly from [InvoiceLM by Divya52](https://huggingface.co/datasets/Divya52/indian-gst-invoices) (CC BY 4.0). Accuracy on real scans hasn't been measured.

## Approaches

**OCR + rules.** Run OCR (RapidOCR or Windows OCR), find the table columns, assemble rows, parse amounts and check the GST arithmetic. Photos get deskewed and perspective-corrected first. A second OCR engine has to agree on each HSN code.

**Local vision model.** Send the image to Qwen3.5-9B running locally through llama.cpp (2-bit GGUF, about 7 s per invoice on a 6 GB GPU). A checker that doesn't need labels keeps a line only if:

- tax = taxable value x rate,
- the invoice actually prints a per-line tax column, and
- the lines add up to the printed total.

## Results

| Method | Test set | Correct | Wrong | Withheld | Invoices fully correct |
|---|---|---:|---:|---:|---:|
| Vision model + checker | 25 new photos (classic, thermal, minimal, handwritten) | 45 | 0 | 44 | 14 / 25 |
| Vision model without the totals check | 40 invoices | more | 3 | | |
| OCR + rules, enhanced scans | 20 amounts | 16 | 0 | 4 | |
| OCR + rules, HSN re-check | 4 new photos | 4 | 0 | 5 | 1 / 4 |
| Qwen2.5-0.5B LoRA fine-tune | 24 structured examples | 24/24 valid JSON | | | 0 / 24 (rules: 24 / 24) |

The totals check is what got wrong outputs to zero. Thermal receipts that only print totals can't be checked line by line, so their lines are withheld.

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
