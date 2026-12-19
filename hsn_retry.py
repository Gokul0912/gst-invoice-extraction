"""Crop only disputed HSN cells for independent OCR, without reading labels."""

import argparse
import json
import math
from pathlib import Path

from PIL import Image, ImageOps

from table_parser import parse, verify_hsn_rows


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def bounds(boxes):
    x0 = min(word["x"] for word in boxes)
    y0 = min(word["y"] for word in boxes)
    x1 = max(word["x"] + word["width"] for word in boxes)
    y1 = max(word["y"] + word["height"] for word in boxes)
    return x0, y0, x1, y1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    output = args.folder / "hsn-retry"
    output.mkdir(exist_ok=False)
    manifest = []
    for image in sorted(args.folder.glob("sample-*.jpg")):
        sample = image.stem
        for variant in ("rapid", "rectified"):
            primary = args.folder / f"{sample}.{variant}.ocr.json"
            reference = args.folder / f"{sample}.{'rectified.verify.' if variant == 'rectified' else ''}ocr.json"
            if not primary.exists() or not reference.exists():
                continue
            report = parse(read(primary))
            verify_hsn_rows(report, read(reference))
            source = args.folder / f"{sample}.rectified.png" if variant == "rectified" else image
            with Image.open(source) as opened:
                pixels = opened.convert("L")
            for index, item in enumerate(report["items"]):
                if not item.get("hsn_crop_needed"):
                    continue
                x0, y0, x1, y1 = bounds(item["hsn_boxes"])
                height = y1 - y0
                # Small margins only. Avoid pulling in the row above/below.
                crop_box = (max(0, math.floor(x0 - .25 * height)),
                            max(0, math.floor(y0 - .07 * height)),
                            min(pixels.width, math.ceil(x1 + .25 * height)),
                            min(pixels.height, math.ceil(y1 + .07 * height)))
                cell = pixels.crop(crop_box)
                scaled = cell.resize((cell.width * 3, cell.height * 3), Image.Resampling.LANCZOS)
                target = f"{sample}.{variant}.{index}.png"
                ImageOps.expand(ImageOps.autocontrast(scaled), border=24, fill=255).save(output / target)
                manifest.append({"file": target, "box": crop_box, "hsn": item["hsn_sac"]})
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf8")
    print(f"Prepared {len(manifest)} disputed HSN crops")


if __name__ == "__main__":
    main()
