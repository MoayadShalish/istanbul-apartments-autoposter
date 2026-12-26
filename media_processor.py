#!/usr/bin/env python3
"""Download, filter out branded welcome-card photos, and normalize up to 20 apartment photos.

Ensures every image meets Meta Graph API requirements for Instagram & Facebook carousels:
- Automatically skips photos containing the source company's welcome card / logo
  (via free local Tesseract OCR + corporate purple-on-white card signature)
- Format: baseline RGB JPEG
- File size: well below 8 MB (typically 150-400 KB)
- Uniform aspect ratio across all carousel items:
  - '1:1' (default): 1080x1080 — ideal for mixed landscape + portrait apartment galleries
  - '4:5':           1080x1350 — maximum vertical feed height on mobile
"""

from __future__ import annotations

import io
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

ASPECT_PRESETS: dict[str, tuple[int, int]] = {
    "1:1": (1080, 1080),
    "4:5": (1080, 1350),
    "4:3": (1200, 900),
}

_BRAND_OCR_KEYWORDS = (
    "indigo",
    "indico",
    "ndigo",
    "staywith",
    "stay with",
    "thank you for choosing",
    "wishing you a wonderful",
    "valuable guest",
    "valued guest",
    "dear guest",
    "enjoy your stay",
    "wifi password",
)


def _download_image(url: str, timeout: int = 25) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _has_purple_brand_card(img: Image.Image) -> bool:
    """Detect the source company's distinctive deep-purple logo on a white welcome card."""
    hsv = img.convert("HSV").resize((270, 270))
    pixels = list(hsv.getdata())
    total = len(pixels)
    purple = sum(1 for h, s, v in pixels if 180 <= h <= 215 and s >= 90 and 40 <= v <= 190)
    bright_white = sum(1 for _, s, v in pixels if s <= 35 and v >= 200)
    return (purple / total) >= 0.0035 and (bright_white / total) >= 0.15


def _has_branded_ocr_text(img: Image.Image) -> str | None:
    """Run free local Tesseract OCR on an upscaled grayscale copy to catch branded welcome cards."""
    if not shutil.which("tesseract"):
        return None
    try:
        gray = ImageOps.autocontrast(img.convert("L"))
        # Upscale up to ~2000px on the longest side so small welcome-card text is readable
        w, h = gray.size
        scale = min(2.0, 2160.0 / max(w, h))
        if scale > 1.05:
            gray = gray.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
        with tempfile.NamedTemporaryFile(suffix=".png") as tmp:
            gray.save(tmp.name)
            text = subprocess.check_output(
                ["tesseract", tmp.name, "stdout", "--psm", "11"],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=15,
            )
        low = " ".join(text.lower().split())
        for kw in _BRAND_OCR_KEYWORDS:
            if kw in low:
                return kw
    except Exception:
        return None
    return None


def detect_branded_card(img: Image.Image) -> str | None:
    """Return a reason string if the image contains the source company's branded card, else None."""
    if _has_purple_brand_card(img):
        return "purple_brand_card_signature"
    ocr_hit = _has_branded_ocr_text(img)
    if ocr_hit:
        return f"ocr_keyword:{ocr_hit}"
    return None


def process_gallery(
    image_urls: list[str],
    output_dir: Path,
    max_images: int = 20,
    aspect_ratio: str = "1:1",
    jpeg_quality: int = 88,
    filter_branded_cards: bool = True,
) -> list[dict[str, Any]]:
    """Download, filter out branded welcome-card photos, orient, crop/resize, and save JPEGs."""
    target_size = ASPECT_PRESETS.get(aspect_ratio, ASPECT_PRESETS["1:1"])
    output_dir.mkdir(parents=True, exist_ok=True)

    # Clear previous run's staged images so the repo stays lightweight
    for old in output_dir.glob("*.jpg"):
        old.unlink(missing_ok=True)

    processed: list[dict[str, Any]] = []
    skipped_branded = 0

    for url in image_urls:
        if len(processed) >= max_images:
            break
        try:
            raw_bytes = _download_image(url)
            with Image.open(io.BytesIO(raw_bytes)) as img:
                img = ImageOps.exif_transpose(img)
                orig_w, orig_h = img.size
                if orig_w < 320 or orig_h < 320:
                    continue
                if img.mode != "RGB":
                    img = img.convert("RGB")

                fitted = ImageOps.fit(
                    img,
                    target_size,
                    method=Image.Resampling.LANCZOS,
                    centering=(0.5, 0.5),
                )

                if filter_branded_cards:
                    reason = detect_branded_card(fitted)
                    if reason:
                        skipped_branded += 1
                        print(f"Filtered out branded card image ({reason}): {url}")
                        continue

                index = len(processed) + 1
                filename = f"{index:02d}.jpg"
                out_path = output_dir / filename
                fitted.save(
                    out_path,
                    format="JPEG",
                    quality=jpeg_quality,
                    optimize=True,
                    progressive=False,
                )
                size_bytes = out_path.stat().st_size
                processed.append(
                    {
                        "index": index,
                        "filename": filename,
                        "path": str(out_path),
                        "original_size": f"{orig_w}x{orig_h}",
                        "final_size": f"{target_size[0]}x{target_size[1]}",
                        "aspect_ratio": aspect_ratio,
                        "size_kb": round(size_bytes / 1024, 1),
                    }
                )
        except Exception as exc:
            print(f"Skipping image due to download/process error ({exc})")
            continue

    if skipped_branded:
        print(f"Removed {skipped_branded} photo(s) containing source company branding/welcome card.")
    return processed
