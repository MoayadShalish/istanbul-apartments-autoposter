#!/usr/bin/env python3
"""Main orchestrator: scrape -> fetch up to 20 gallery photos -> normalize aspect ratio -> publish."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from caption import build_caption
from publisher import MetaAPIError, publish_facebook_album, publish_instagram_carousel
from scraper import scrape_apartments, scrape_gallery_images

DATA_DIR = Path("data")
MEDIA_DIR = Path("media/current")
APARTMENTS_FILE = DATA_DIR / "apartments.json"
POSTED_FILE = DATA_DIR / "posted.json"
PENDING_FILE = DATA_DIR / "pending_post.json"
LAST_POST_FILE = DATA_DIR / "last_post.json"
SLOTS_FILE = DATA_DIR / "slots.json"

TRT = timezone(timedelta(hours=3))
# Target posting times in Türkiye Time (hour, minute, label)
# Each slot stays eligible from 15 min before until 3 hours after its target time.
TARGET_SLOTS: tuple[tuple[int, int, str], ...] = (
    (9, 30, "0930"),   # 09:15 - 12:30 TRT
    (13, 0, "1300"),   # 12:45 - 16:00 TRT
    (18, 0, "1800"),   # 17:45 - 21:00 TRT
    (22, 0, "2200"),   # 21:45 - 23:59 TRT
)


def active_trt_slot_key(now_utc: datetime | None = None) -> str | None:
    """Return the active TRT slot key if now falls inside a slot's window, else None."""
    now_trt = (now_utc or datetime.now(timezone.utc)).astimezone(TRT)
    now_mins = now_trt.hour * 60 + now_trt.minute
    date_str = now_trt.strftime("%Y-%m-%d")
    for hour, minute, label in TARGET_SLOTS:
        target_mins = hour * 60 + minute
        if target_mins - 15 <= now_mins <= min(23 * 60 + 59, target_mins + 180):
            return f"{date_str}_{label}"
    return None


def current_trt_slot_key(now_utc: datetime | None = None) -> str:
    """Return active TRT slot key, or nearest target slot key for manual runs."""
    active = active_trt_slot_key(now_utc)
    if active:
        return active
    now_trt = (now_utc or datetime.now(timezone.utc)).astimezone(TRT)
    now_mins = now_trt.hour * 60 + now_trt.minute
    best_label = min(
        TARGET_SLOTS,
        key=lambda s: abs((s[0] * 60 + s[1]) - now_mins),
    )[2]
    return f"{now_trt.strftime('%Y-%m-%d')}_{best_label}"


def is_slot_already_posted(slot_key: str) -> bool:
    slots: dict[str, Any] = _load_json(SLOTS_FILE, {})
    return slot_key in slots


def mark_slot_posted(slot_key: str, apt_id: str) -> None:
    slots: dict[str, Any] = _load_json(SLOTS_FILE, {})
    slots[slot_key] = {
        "apartment_id": apt_id,
        "posted_at": datetime.now(timezone.utc).isoformat(),
    }
    # Keep only the most recent 120 slot entries (~30 days)
    if len(slots) > 120:
        for old_key in sorted(slots.keys())[:-120]:
            slots.pop(old_key, None)
    _save_json(SLOTS_FILE, slots)


def _load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return default


def _save_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def select_next_apartment(
    apartments: list[dict[str, Any]],
    posted_map: dict[str, dict[str, Any]],
    cycle_when_exhausted: bool = True,
) -> dict[str, Any] | None:
    unposted = [apt for apt in apartments if apt["id"] not in posted_map]
    if unposted:
        return unposted[0]
    if cycle_when_exhausted and apartments:
        already = sorted(
            apartments,
            key=lambda a: posted_map.get(a["id"], {}).get("last_posted_at", ""),
        )
        return already[0]
    return None


def _resolve_public_media_urls(images_meta: list[dict[str, Any]]) -> list[str]:
    """Build public HTTPS URLs for staged images (used by Instagram Graph API)."""
    base = os.environ.get("PUBLIC_MEDIA_BASE_URL", "").strip().rstrip("/")
    if not base:
        repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
        branch = os.environ.get("GITHUB_REF_NAME", "main").strip() or "main"
        if repo:
            base = f"https://raw.githubusercontent.com/{repo}/{branch}/media/current"
    if not base:
        return []
    cache_bust = int(time.time())
    return [f"{base}/{item['filename']}?v={cache_bust}" for item in images_meta]


def prepare_next_post(
    skip_scrape: bool = False,
    model_type: str | None = None,
    city: str | None = None,
    max_images: int = 20,
    aspect_ratio: str = "1:1",
    cycle_when_exhausted: bool = True,
) -> dict[str, Any] | None:
    if skip_scrape and APARTMENTS_FILE.exists():
        apartments = _load_json(APARTMENTS_FILE, [])
        if model_type:
            allowed = {m.strip().lower() for m in model_type.split(",") if m.strip()}
            apartments = [a for a in apartments if (a.get("model_type") or "").lower() in allowed]
        if city:
            allowed_cities = {c.strip().lower() for c in city.split(",") if c.strip()}
            apartments = [a for a in apartments if (a.get("city") or "").lower() in allowed_cities]
        print(f"Loaded {len(apartments)} cached apartments from {APARTMENTS_FILE}")
    else:
        apartments = scrape_apartments(model_type=model_type, city=city)
        _save_json(APARTMENTS_FILE, apartments)
        print(f"Scraped {len(apartments)} apartments -> {APARTMENTS_FILE}")

    if not apartments:
        print("No apartments matched the filters.", file=sys.stderr)
        return None

    posted_map: dict[str, dict[str, Any]] = _load_json(POSTED_FILE, {})
    apt = select_next_apartment(apartments, posted_map, cycle_when_exhausted=cycle_when_exhausted)
    if not apt:
        print("All apartments have been posted and cycling is disabled.")
        return None

    # Fetch extra gallery candidates so up to `max_images` clean photos remain after filtering branded cards
    gallery_urls: list[str] = []
    detail_url = apt.get("source_detail_url")
    if detail_url:
        try:
            gallery_urls = scrape_gallery_images(detail_url, max_images=max_images + 10)
        except Exception as exc:
            print(f"Warning: detail gallery scrape failed ({exc}); falling back to cover photo.")
    if not gallery_urls:
        gallery_urls = list(apt.get("images") or ([apt["image_url"]] if apt.get("image_url") else []))

    from media_processor import process_gallery

    print(f"Processing {len(gallery_urls)} gallery photos -> {aspect_ratio} JPEGs in {MEDIA_DIR}/")
    processed_images = process_gallery(
        gallery_urls,
        output_dir=MEDIA_DIR,
        max_images=max_images,
        aspect_ratio=aspect_ratio,
    )
    if not processed_images:
        print("ERROR: Could not process any valid images for this listing.", file=sys.stderr)
        return None

    ig_caption = build_caption(apt, platform="instagram")
    fb_caption = build_caption(apt, platform="facebook")

    pending = {
        "id": apt["id"],
        "title": apt["title"],
        "city": apt["city"],
        "model_type": apt["model_type"],
        "source_price": apt.get("source_price"),
        "price": apt.get("price"),
        "currency": apt.get("currency"),
        "price_period": apt.get("price_period"),
        "aspect_ratio": aspect_ratio,
        "image_count": len(processed_images),
        "images": processed_images,
        "instagram_caption": ig_caption,
        "facebook_caption": fb_caption,
        "prepared_at": datetime.now(timezone.utc).isoformat(),
    }
    _save_json(PENDING_FILE, pending)
    return pending


def print_preview(pending: dict[str, Any], platforms: list[str]) -> None:
    print("\n" + "=" * 64)
    print(f"[PREVIEW] {pending['title']} ({pending['city']})")
    print(
        f"Price markup: {pending['source_price']} -> {pending['price']} "
        f"{pending['currency']} / {pending['price_period']}"
    )
    print(
        f"Prepared images: {pending['image_count']} JPEGs @ {pending['aspect_ratio']} "
        f"({pending['images'][0]['final_size']})"
    )
    for img in pending["images"][:5]:
        print(
            f"  - {img['path']} (orig {img['original_size']} -> {img['final_size']}, {img['size_kb']} KB)"
        )
    if pending["image_count"] > 5:
        print(f"  ... and {pending['image_count'] - 5} more images in {MEDIA_DIR}/")

    if "instagram" in platforms:
        print("\n--- Instagram Caption ---\n" + pending["instagram_caption"])
    if "facebook" in platforms:
        print("\n--- Facebook Caption ---\n" + pending["facebook_caption"])
    print("=" * 64)


def publish_prepared(platforms: list[str], max_images: int = 20) -> int:
    pending = _load_json(PENDING_FILE, None)
    if not pending:
        print(f"ERROR: {PENDING_FILE} not found. Run --prepare-only first.", file=sys.stderr)
        return 1

    access_token = os.environ.get("META_ACCESS_TOKEN", "").strip()
    fb_page_id = os.environ.get("FB_PAGE_ID", "").strip()
    ig_user_id = os.environ.get("IG_USER_ID", "").strip()

    if not access_token:
        print("ERROR: META_ACCESS_TOKEN is not set.", file=sys.stderr)
        return 1
    if "facebook" in platforms and not fb_page_id:
        print("ERROR: FB_PAGE_ID is not set for facebook publishing.", file=sys.stderr)
        return 1
    if "instagram" in platforms and not ig_user_id:
        print("ERROR: IG_USER_ID is not set for instagram publishing.", file=sys.stderr)
        return 1

    image_paths = [Path(item["path"]) for item in pending["images"] if Path(item["path"]).exists()]
    public_urls = _resolve_public_media_urls(pending["images"])

    results: dict[str, Any] = {}
    any_error = False
    published_any = False

    if "facebook" in platforms:
        try:
            fb_res = publish_facebook_album(
                page_id=fb_page_id,
                access_token=access_token,
                image_paths=image_paths,
                caption=pending["facebook_caption"],
                max_images=max_images,
            )
            results["facebook"] = fb_res
            published_any = True
            print(f"Published Facebook multi-photo post: {fb_res}")
        except MetaAPIError as exc:
            any_error = True
            results["facebook_error"] = str(exc)
            print(f"Facebook publish failed: {exc}", file=sys.stderr)

    if "instagram" in platforms:
        if not public_urls:
            any_error = True
            msg = (
                "No public media base URL available for Instagram. "
                "Keep the GitHub repo public (auto-detected) or set PUBLIC_MEDIA_BASE_URL."
            )
            results["instagram_error"] = msg
            print(f"Instagram publish failed: {msg}", file=sys.stderr)
        else:
            try:
                ig_res = publish_instagram_carousel(
                    ig_user_id=ig_user_id,
                    access_token=access_token,
                    public_image_urls=public_urls,
                    caption=pending["instagram_caption"],
                    max_images=max_images,
                )
                results["instagram"] = ig_res
                published_any = True
                print(f"Published Instagram carousel: {ig_res}")
            except MetaAPIError as exc:
                any_error = True
                results["instagram_error"] = str(exc)
                print(f"Instagram publish failed: {exc}", file=sys.stderr)

    now_iso = datetime.now(timezone.utc).isoformat()
    pending["published_at"] = now_iso
    pending["results"] = results
    _save_json(LAST_POST_FILE, pending)

    if published_any:
        posted_map: dict[str, dict[str, Any]] = _load_json(POSTED_FILE, {})
        prev = posted_map.get(pending["id"], {})
        posted_map[pending["id"]] = {
            "title": pending["title"],
            "city": pending["city"],
            "price": pending["price"],
            "image_count": pending["image_count"],
            "last_posted_at": now_iso,
            "post_count": int(prev.get("post_count", 0)) + 1,
            "last_results": results,
        }
        _save_json(POSTED_FILE, posted_map)
        slot_key = current_trt_slot_key()
        mark_slot_posted(slot_key, pending["id"])
        print(f"Recorded completed schedule slot: {slot_key}")

    return 1 if any_error else 0


def _parse_int_env(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    digits = "".join(ch for ch in raw.split()[0] if ch.isdigit())
    return int(digits) if digits else default


def _clean_filter_env(name: str) -> str | None:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    low = raw.lower()
    if " or " in low or low.startswith("e.g.") or "(default)" in low:
        return None
    return raw


def _write_github_output(key: str, value: str) -> None:
    out_file = os.environ.get("GITHUB_OUTPUT")
    if out_file:
        with open(out_file, "a", encoding="utf-8") as fh:
            fh.write(f"{key}={value}\n")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Free Instagram & Facebook 20-image carousel auto-poster."
    )
    parser.add_argument(
        "--check-slot",
        action="store_true",
        help="Check if the current TRT schedule slot still needs to post and write GITHUB_OUTPUT",
    )
    parser.add_argument(
        "--platforms",
        default=os.environ.get("PLATFORMS", "instagram,facebook"),
        help="Comma-separated platforms: instagram,facebook",
    )
    parser.add_argument(
        "--max-images",
        type=int,
        default=_parse_int_env("MAX_IMAGES", 20),
        help="Max images per carousel post (default: 20)",
    )
    parser.add_argument(
        "--aspect-ratio",
        default=os.environ.get("ASPECT_RATIO", "1:1").split()[0],
        choices=["1:1", "4:5", "4:3"],
        help="Normalized aspect ratio for all carousel images (default: 1:1)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=os.environ.get("DRY_RUN", "").lower() in ("1", "true", "yes"),
        help="Prepare images and preview captions without calling Meta API",
    )
    parser.add_argument(
        "--prepare-only",
        action="store_true",
        help="Scrape and prepare up to 20 images into media/current/ without publishing",
    )
    parser.add_argument(
        "--publish-prepared",
        action="store_true",
        help="Publish the post prepared in data/pending_post.json",
    )
    parser.add_argument("--skip-scrape", action="store_true", help="Use cached data/apartments.json")
    parser.add_argument("--model-type", default=_clean_filter_env("MODEL_TYPE"))
    parser.add_argument("--city", default=_clean_filter_env("CITY_FILTER"))
    parser.add_argument(
        "--no-cycle",
        action="store_true",
        default=os.environ.get("CYCLE_WHEN_EXHAUSTED", "true").lower() in ("0", "false", "no"),
    )
    args = parser.parse_args()

    if args.check_slot:
        slot_key = active_trt_slot_key()
        if not slot_key:
            _write_github_output("slot_key", "none")
            _write_github_output("should_run", "false")
            print("Outside active TRT posting windows -> should_run=false")
            sys.exit(0)
        already = is_slot_already_posted(slot_key)
        should_run = "false" if already else "true"
        _write_github_output("slot_key", slot_key)
        _write_github_output("should_run", should_run)
        print(f"TRT slot {slot_key}: already_posted={already} -> should_run={should_run}")
        sys.exit(0)

    platforms = [p.strip().lower() for p in args.platforms.split(",") if p.strip()]

    if args.publish_prepared:
        sys.exit(publish_prepared(platforms=platforms, max_images=args.max_images))

    pending = prepare_next_post(
        skip_scrape=args.skip_scrape,
        model_type=args.model_type,
        city=args.city,
        max_images=args.max_images,
        aspect_ratio=args.aspect_ratio,
        cycle_when_exhausted=not args.no_cycle,
    )
    if not pending:
        sys.exit(1)

    print_preview(pending, platforms)
    if args.dry_run or args.prepare_only:
        sys.exit(0)

    sys.exit(publish_prepared(platforms=platforms, max_images=args.max_images))


if __name__ == "__main__":
    main()
