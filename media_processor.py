#!/usr/bin/env python3
"""Download and normalize up to 20 apartment photos to social-media-safe JPEG aspect ratios.

Ensures every image meets Meta Graph API requirements for Instagram & Facebook carousels:
- Format: baseline RGB JPEG
- File size: well below 8 MB (typically 150-400 KB)
- Uniform aspect ratio across all carousel items:
  - '1:1' (default): 1080x1080 — ideal for mixed landscape + portrait apartment galleries
  - '4:5':           1080x1350 — maximum vertical feed height on mobile
"""

from __future__ import annotations

import io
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


def _download_image(url: str, timeout: int = 25) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def process_gallery(
    image_urls: list[str],
    output_dir: Path,
    max_images: int = 20,
    aspect_ratio: str = "1:1",
    jpeg_quality: int = 88,
) -> list[dict[str, Any]]:
    """Download, orient, crop/resize, and save up to `max_images` uniform JPEGs."""
    target_size = ASPECT_PRESETS.get(aspect_ratio, ASPECT_PRESETS["1:1"])
    output_dir.mkdir(parents=True, exist_ok=True)

    # Clear previous run's staged images so the repo stays lightweight
    for old in output_dir.glob("*.jpg"):
        old.unlink(missing_ok=True)

    processed: list[dict[str, Any]] = []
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

    return processed
