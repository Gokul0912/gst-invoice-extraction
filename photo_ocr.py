"""Run RapidOCR before and after automatic document perspective correction."""

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).with_name(".ocr-deps")))
import cv2
import numpy as np
from rapidocr_onnxruntime import RapidOCR


def document_quad(image):
    height, width = image.shape[:2]
    scale = min(1, 800 / max(height, width))
    gray = cv2.cvtColor(cv2.resize(image, None, fx=scale, fy=scale), cv2.COLOR_BGR2GRAY)
    smooth = cv2.GaussianBlur(gray, (5, 5), 0)
    _, bright = cv2.threshold(smooth, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    bright = cv2.morphologyEx(bright, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    edges = cv2.dilate(cv2.Canny(smooth, 45, 120), np.ones((3, 3), np.uint8))
    candidates = []
    for mask in (bright, edges):
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:5]:
            quad = cv2.approxPolyDP(contour, 0.02 * cv2.arcLength(contour, True), True)
            area = cv2.contourArea(quad) / gray.size
            if len(quad) != 4 or not 0.48 <= area <= 0.99 or not cv2.isContourConvex(quad):
                continue
            points = quad.reshape(4, 2)
            # A contour on the image border can be a clipped page, not a corner.
            if np.any(points <= 2) or np.any(points >= np.array(gray.shape[::-1]) - 3):
                continue
            top, bottom = np.array(sorted(points.tolist(), key=lambda p: p[1])).reshape(2, 2, 2)
            tl, tr = sorted(top.tolist())
            bl, br = sorted(bottom.tolist())
            ordered = np.array([tl, tr, br, bl], dtype=np.float32) / scale
            if min(np.linalg.norm(ordered - np.roll(ordered, 1, axis=0), axis=1)) > 0.4 * min(width, height):
                candidates.append((area, ordered))
    return max(candidates, key=lambda entry: entry[0])[1] if candidates else None


def rectify(image, quad):
    tl, tr, br, bl = quad
    width = round(max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl)))
    height = round(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr)))
    destination = np.array([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]],
                           dtype=np.float32)
    return cv2.warpPerspective(image, cv2.getPerspectiveTransform(quad, destination),
                               (width, height), borderValue=(255, 255, 255))


def recognize(engine, image):
    entries, _ = engine(image, return_word_box=True)
    lines = []
    for quad, text, confidence, boxes, tokens, _ in entries or []:
        tl, tr, br, bl = np.asarray(quad, dtype=float)
        words = []
        matches = list(re.finditer(r"\S+", text))
        use_word_boxes = len(matches) > 1 and len(boxes) == len(matches) and (
            [match.group() for match in matches] == list(tokens)
        )
        for index, match in enumerate(matches):
            left, right = match.start() / len(text), match.end() / len(text)
            points = np.array([tl + left * (tr - tl), tl + right * (tr - tl),
                               bl + right * (br - bl), bl + left * (br - bl)])
            if use_word_boxes:
                points = np.asarray(boxes[index], dtype=float)
            x, y = points.min(axis=0)
            width, height = points.max(axis=0) - (x, y)
            words.append({"text": match.group(), "x": float(x), "y": float(y),
                          "width": float(width), "height": float(height)})
        lines.append({"text": text, "confidence": float(confidence), "words": words})
    return {"engine": "RapidOCR 1.4.4 CPU", "lines": lines}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    engine = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)
    manifest = []
    for path in sorted(args.folder.glob("sample-*.jpg")):
        image = cv2.imread(str(path))
        if image is None:
            raise ValueError(f"Could not read {path}")
        quad = document_quad(image)
        photos = [("rapid", image)]
        if quad is not None:
            corrected = rectify(image, quad)
            cv2.imwrite(str(path.with_suffix(".rectified.png")), corrected)
            photos.append(("rectified", corrected))
        summary = {"sample": path.stem, "page_quad": quad.tolist() if quad is not None else None}
        for variant, pixels in photos:
            report = recognize(engine, pixels)
            path.with_suffix(f".{variant}.ocr.json").write_text(json.dumps(report), encoding="utf8")
            summary[variant + "_spans"] = len(report["lines"])
        manifest.append(summary)
        print(summary, flush=True)
    (args.folder / "perspective.json").write_text(json.dumps(manifest, indent=2), encoding="utf8")


if __name__ == "__main__":
    main()
