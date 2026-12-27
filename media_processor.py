#!/usr/bin/env python3
"""Download, filter out branded welcome-card/banner photos, and normalize up to 20 apartment photos.

Two-stage free branded-photo detector (runs at full resolution before downscaling):
1. Indigo welcome-card geometry detector: detects the distinctive deep indigo-violet
   ribbon stripe directly bordering a bright-white card body (catches close-ups,
   angled shots, warm-lit shots, and out-of-focus counter cards while ignoring
   blue bathroom tiles, accent walls, and thin chrome reflections).
2. Full-resolution ROI-cropped + full-frame Tesseract OCR: crops every indigo+white
   candidate region at full original resolution, upscales, and checks for brand/welcome-card
   keywords (catches promotional banners, welcome cards, Wi-Fi signs, etc.).

Ensures every kept image meets Meta Graph API requirements for Instagram & Facebook carousels:
- Format: baseline RGB JPEG, < 8 MB
- Uniform aspect ratio across all carousel items ('1:1' 1080x1080 or '4:5' 1080x1350)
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
    "invico",
    "ndigo",
    "indig",
    "ndico",
    "inoigo",
    "staywith",
    "stay with",
    "property management",
    "elevate your stay",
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


def _crop_to_aspect(img: Image.Image, target_size: tuple[int, int]) -> Image.Image:
    """Center-crop to the target aspect ratio while preserving full original resolution."""
    w, h = img.size
    target_ratio = target_size[0] / target_size[1]
    cur_ratio = w / h
    if cur_ratio > target_ratio:
        new_w = max(1, int(round(h * target_ratio)))
        left = (w - new_w) // 2
        return img.crop((left, 0, left + new_w, h))
    if cur_ratio < target_ratio:
        new_h = max(1, int(round(w / target_ratio)))
        top = (h - new_h) // 2
        return img.crop((0, top, w, top + new_h))
    return img


def _find_card_candidates(img: Image.Image) -> tuple[bool, list[tuple[int, int, int, int]]]:
    """Locate indigo-violet stripes bordering bright-white regions.

    Returns (definite_welcome_card, ocr_roi_boxes_in_img_coords).
    """
    w, h = img.size
    small_sz = 360
    small = img.resize((small_sz, small_sz), Image.Resampling.BILINEAR)
    hsv = small.convert("HSV")
    px = hsv.load()

    # Collect indigo/blue-violet pixels that have bright white pixels to their right
    pts: list[tuple[int, int, int, int]] = []
    for y in range(small_sz):
        for x in range(small_sz):
            hh, ss, vv = px[x, y]
            if 160 <= hh <= 215 and ss >= 55 and 25 <= vv <= 205:
                w_cnt = 0
                for dx in (3, 6, 9, 12, 15):
                    nx = x + dx
                    if nx < small_sz:
                        _, s2, v2 = px[nx, y]
                        if s2 <= 42 and v2 >= 180:
                            w_cnt += 1
                if w_cnt >= 3:
                    pts.append((x, y, hh, vv))

    # Fast 12px-bucket connected-component clustering
    buckets: dict[tuple[int, int], list[int]] = {}
    for idx, (x, y, _, _) in enumerate(pts):
        buckets.setdefault((x // 12, y // 12), []).append(idx)

    used = [False] * len(pts)
    definite_card = False
    ocr_boxes: list[tuple[int, int, int, int]] = []

    for i in range(len(pts)):
        if used[i]:
            continue
        stack = [i]
        used[i] = True
        comp: list[tuple[int, int, int, int]] = []
        while stack:
            cur = stack.pop()
            cx, cy, ch, cv = pts[cur]
            comp.append((cx, cy, ch, cv))
            bx, by = cx // 12, cy // 12
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for j in buckets.get((bx + dx, by + dy), ()):
                        if not used[j]:
                            used[j] = True
                            stack.append(j)

        if len(comp) < 12:
            continue

        xs = [c[0] for c in comp]
        ys = [c[1] for c in comp]
        hs = sorted(c[2] for c in comp)
        vs = sorted(c[3] for c in comp)
        med_h = hs[len(hs) // 2]
        med_v = vs[len(vs) // 2]
        minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)
        bw = max(1, maxx - minx)
        bh = max(1, maxy - miny)

        # Measure whiteness of the card body directly to the right of the indigo stripe
        rx0 = min(small_sz - 1, maxx + 2)
        rx1 = min(small_sz, maxx + max(12, int(bh * 1.3)))
        ry0 = max(0, miny)
        ry1 = min(small_sz, maxy + 1)
        tot_body = 0
        wht_body = 0
        for yy in range(ry0, ry1):
            for xx in range(rx0, rx1):
                tot_body += 1
                _, sb, vb = px[xx, yy]
                if sb <= 45 and vb >= 175:
                    wht_body += 1
        wht_ratio = wht_body / max(1, tot_body)

        # Definite physical Indigo welcome card signature:
        # compact DARK indigo stripe (172 <= med_h <= 198, med_v <= 145) bordering a bright-white card body
        if (
            len(comp) >= 45
            and 172 <= med_h <= 198
            and med_v <= 145
            and 8 <= bw <= 150
            and 14 <= bh <= 180
            and wht_ratio >= 0.78
        ):
            definite_card = True

        # Propose tight ROI (extended right to include card text) for full-res OCR verification
        if bw >= 5 and bh >= 8:
            x0 = max(0, minx - int(bh * 0.25))
            y0 = max(0, miny - int(bh * 0.35))
            x1 = min(small_sz, maxx + max(30, int(bh * 2.0)))
            y1 = min(small_sz, maxy + int(bh * 0.35))
            ocr_boxes.append(
                (
                    int(x0 * w / small_sz),
                    int(y0 * h / small_sz),
                    int(x1 * w / small_sz),
                    int(y1 * h / small_sz),
                )
            )

    # Sort largest ROIs first and cap to 5 to keep runtime fast
    ocr_boxes.sort(key=lambda b: (b[2] - b[0]) * (b[3] - b[1]), reverse=True)
    return definite_card, ocr_boxes[:5]


def _ocr_image_for_brand(img: Image.Image, psms: tuple[str, ...] = ("6", "11")) -> str | None:
    """Run Tesseract OCR on a single image/crop and return matched brand keyword if found."""
    if not shutil.which("tesseract"):
        return None
    try:
        gray = ImageOps.autocontrast(img.convert("L"))
        longest = max(gray.size)
        if longest < 1200:
            scale = min(3.0, 1200.0 / max(1, longest))
            gray = gray.resize((int(gray.width * scale), int(gray.height * scale)), Image.Resampling.LANCZOS)
        elif longest > 2000:
            scale = 2000.0 / longest
            gray = gray.resize((int(gray.width * scale), int(gray.height * scale)), Image.Resampling.LANCZOS)

        with tempfile.NamedTemporaryFile(suffix=".png") as tmp:
            gray.save(tmp.name)
            for psm in psms:
                text = subprocess.check_output(
                    ["tesseract", tmp.name, "stdout", "--psm", psm],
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
    """Return a reason string if the image contains the source company's card/banner, else None.

    Best called on the aspect-cropped full-resolution image BEFORE downscaling to 1080x1080.
    """
    definite_card, roi_boxes = _find_card_candidates(img)
    if definite_card:
        return "welcome_card_geometry"

    for box in roi_boxes:
        hit = _ocr_image_for_brand(img.crop(box), psms=("6", "11"))
        if hit:
            return f"roi_ocr:{hit}"

    # Fallback full-frame OCR to catch text banners without purple stripes
    full_hit = _ocr_image_for_brand(img, psms=("11",))
    if full_hit:
        return f"full_ocr:{full_hit}"

    return None


def process_gallery(
    image_urls: list[str],
    output_dir: Path,
    max_images: int = 20,
    aspect_ratio: str = "1:1",
    jpeg_quality: int = 88,
    filter_branded_cards: bool = True,
) -> list[dict[str, Any]]:
    """Download, filter out branded welcome-card/banner photos, crop/resize, and save JPEGs."""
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

                # Preserve full resolution during crop so branded-card detection sees sharp text
                cropped_hi_res = _crop_to_aspect(img, target_size)

                if filter_branded_cards:
                    reason = detect_branded_card(cropped_hi_res)
                    if reason:
                        skipped_branded += 1
                        print(f"Filtered out branded card image ({reason}): {url}")
                        continue

                fitted = cropped_hi_res.resize(target_size, Image.Resampling.LANCZOS)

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
