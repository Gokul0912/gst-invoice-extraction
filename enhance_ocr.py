"""Generate a deskewed, locally contrast-enhanced OCR retry image."""

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter, ImageOps


def deskew_angle(gray):
    thumb = gray.copy()
    thumb.thumbnail((550, 550))
    # Score horizontal text rows, suppressing gradual illumination changes.
    pixels = np.asarray(thumb, dtype=np.float32)
    background = np.asarray(thumb.filter(ImageFilter.GaussianBlur(6)), dtype=np.float32)
    ink = Image.fromarray(np.clip((background - pixels - 12) * 4, 0, 255).astype("uint8"))
    x, y = round(ink.width * 0.08), round(ink.height * 0.1)

    def score(angle):
        rotated = ink.rotate(float(angle), resample=Image.Resampling.BILINEAR)
        region = np.asarray(rotated, dtype=np.float32)[y:ink.height-y, x:ink.width-x]
        return np.var(region.mean(axis=1))

    angles = np.arange(-6, 6.1, 0.5)
    best = max(angles, key=score)
    return float(best) if score(best) > 1.05 * score(0) else 0.0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    manifest = []
    for path in sorted(args.folder.glob("sample-*")):
        if path.suffix.lower() not in (".png", ".jpg", ".jpeg") or path.stem.endswith(".enhanced"):
            continue
        if json.loads(path.with_suffix(".json").read_text(encoding="utf-8-sig"))["level"] == "clean":
            continue
        with Image.open(path) as image:
            gray = ImageOps.exif_transpose(image).convert("L")
        angle = deskew_angle(gray)
        rotated = gray.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=255)
        pixels = np.asarray(rotated, dtype=np.float32)
        background = np.asarray(rotated.filter(ImageFilter.GaussianBlur(28)), dtype=np.float32)
        enhanced = Image.fromarray(np.clip(245 * pixels / np.maximum(background, 30), 0, 255)
                                   .astype("uint8"))
        target = path.with_name(path.stem + ".enhanced.png")
        ImageOps.autocontrast(enhanced, cutoff=0.5).save(target)
        manifest.append({"sample": path.stem, "rotation_degrees": angle, "image": target.name})
    (args.folder / "enhancement.json").write_text(json.dumps(manifest, indent=2), encoding="utf8")
    print(json.dumps(manifest))


if __name__ == "__main__":
    main()
