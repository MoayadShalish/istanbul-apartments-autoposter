#!/usr/bin/env python3
"""Scraper for Istanbul furnished apartments with full gallery extraction and price markup."""

from __future__ import annotations

import argparse
import json
import math
import re
import urllib.request
from pathlib import Path
from typing import Any

BASE_URL = "https://www.staywithindigo.com"
APARTMENTS_URL = f"{BASE_URL}/ar/apartments"
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def fetch_html(url: str = APARTMENTS_URL, timeout: int = 30) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "ar,en-US;q=0.8,en;q=0.7",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _decode_rsc_chunks(html: str) -> str:
    scripts = re.findall(r"<script[^>]*>(.*?)</script>", html, re.S)
    chunks: list[str] = []
    for script in scripts:
        if "self.__next_f.push([1," not in script:
            continue
        match = re.search(r"self\.__next_f\.push\(\[1,(\".*\")\]\)", script, re.S)
        if not match:
            continue
        try:
            chunks.append(json.loads(match.group(1)))
        except json.JSONDecodeError:
            continue
    return "".join(chunks)


def _extract_url_map(html: str) -> dict[str, str]:
    """Map the 8-char hostfullyUid prefix at the end of each slug to its detail URL."""
    hrefs = re.findall(r'href="(/(?:ar|en)/apartments/[a-z0-9-]+)"', html)
    url_map: dict[str, str] = {}
    for href in hrefs:
        suffix = href.rsplit("-", 1)[-1]
        if len(suffix) == 8:
            url_map[suffix] = f"{BASE_URL}{href}"
    return url_map


def apply_price_markup(raw_price: float | int | None) -> int | None:
    """Apply markup: +20% if price < 100, +15% if price >= 100."""
    if raw_price is None:
        return None
    try:
        value = float(raw_price)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None
    multiplier = 1.20 if value < 100 else 1.15
    return int(round(value * multiplier))


def scrape_gallery_images(detail_url: str, max_images: int = 20) -> list[str]:
    """Fetch an individual apartment page and extract up to `max_images` full-res gallery URLs."""
    html = fetch_html(detail_url)
    rsc_text = _decode_rsc_chunks(html)
    pattern = r"https://(?:indigo\.inntrak\.com|orbirental-images\.s3\.amazonaws\.com)[^\"'\s\\]+"
    found = re.findall(pattern, rsc_text)
    if not found:
        found = re.findall(pattern, html)

    unique: list[str] = []
    seen: set[str] = set()
    for url in found:
        clean = url.rstrip("),.;")
        if clean not in seen:
            seen.add(clean)
            unique.append(clean)
        if len(unique) >= max_images:
            break
    return unique


def parse_apartments(html: str) -> list[dict[str, Any]]:
    rsc_text = _decode_rsc_chunks(html)
    url_map = _extract_url_map(html)

    decoder = json.JSONDecoder()
    needle = '"property":{'
    pos = 0
    seen_ids: set[str] = set()
    apartments: list[dict[str, Any]] = []

    while True:
        idx = rsc_text.find(needle, pos)
        if idx == -1:
            break
        start = idx + len('"property":')
        try:
            raw, end = decoder.raw_decode(rsc_text, start)
        except json.JSONDecodeError:
            pos = start + 1
            continue
        pos = end

        if not isinstance(raw, dict) or "id" not in raw or "description" not in raw:
            continue
        prop_id = str(raw["id"])
        if prop_id in seen_ids:
            continue
        seen_ids.add(prop_id)

        if raw.get("isArchived") or raw.get("showInSearch") is False:
            continue

        images = [
            img.get("image")
            for img in (raw.get("images") or [])
            if isinstance(img, dict) and img.get("image")
        ]
        if not images:
            continue

        desc = raw.get("description") or {}
        address = raw.get("address") or {}
        pricing = raw.get("pricing") or {}
        ltr = raw.get("ltr") or {}
        area = raw.get("area") or {}
        availability = raw.get("availability") or {}

        hostfully_uid = str(raw.get("hostfullyUid") or "")
        uid_prefix = hostfully_uid.split("-")[0] if hostfully_uid else ""
        detail_url = url_map.get(uid_prefix, "")

        model_type = raw.get("modelType") or "short_term"
        monthly_rent = ltr.get("monthlyRent")
        nightly_price = pricing.get("price")

        if model_type in ("long_term", "unfurnished") and monthly_rent:
            source_price = monthly_rent
            price_currency = ltr.get("currency") or pricing.get("currency") or "USD"
            price_period = "month"
        else:
            source_price = nightly_price
            price_currency = pricing.get("currency") or "USD"
            price_period = "night"

        marked_up_price = apply_price_markup(source_price)

        apartments.append(
            {
                "id": prop_id,
                "hostfully_uid": hostfully_uid,
                "title": " ".join(str(desc.get("name") or "").split()),
                "short_summary": " ".join(str(desc.get("shortSummary") or "").split()),
                "summary": str(desc.get("summary") or "").strip(),
                "neighborhood_info": str(desc.get("neighborhood") or "").strip(),
                "city": str(address.get("city") or "Istanbul").strip(),
                "bedrooms": raw.get("bedrooms"),
                "beds": raw.get("beds"),
                "bathrooms": raw.get("bathrooms"),
                "max_guests": availability.get("maxGuests"),
                "area_sqm": area.get("size"),
                "model_type": model_type,
                "source_price": source_price,
                "price": marked_up_price,
                "currency": price_currency,
                "price_period": price_period,
                "image_url": images[0],
                "images": images,
                "source_detail_url": detail_url,
                "updated_at": raw.get("updatedAt"),
            }
        )

    return apartments


def scrape_apartments(
    url: str = APARTMENTS_URL,
    model_type: str | None = None,
    city: str | None = None,
) -> list[dict[str, Any]]:
    html = fetch_html(url)
    apartments = parse_apartments(html)

    if model_type:
        allowed = {m.strip().lower() for m in model_type.split(",") if m.strip()}
        apartments = [a for a in apartments if (a.get("model_type") or "").lower() in allowed]

    if city:
        allowed_cities = {c.strip().lower() for c in city.split(",") if c.strip()}
        apartments = [a for a in apartments if (a.get("city") or "").lower() in allowed_cities]

    return apartments


def main() -> None:
    parser = argparse.ArgumentParser(description="Scrape Istanbul furnished apartments.")
    parser.add_argument("--output", default="data/apartments.json", help="Output JSON path")
    parser.add_argument(
        "--model-type",
        default=None,
        help="Optional comma-separated filter: short_term,long_term,unfurnished",
    )
    parser.add_argument(
        "--city",
        default=None,
        help="Optional comma-separated district filter (e.g. Beyoğlu,Şişli)",
    )
    args = parser.parse_args()

    apartments = scrape_apartments(model_type=args.model_type, city=args.city)
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(apartments, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Scraped {len(apartments)} apartments -> {out_path}")


if __name__ == "__main__":
    main()
