#!/usr/bin/env python3
"""Arabic brand-neutral social media caption & hashtag generator (zero links, zero source branding)."""

from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from typing import Any

CURRENCY_SYMBOLS = {
    "USD": "$",
    "EUR": "€",
    "TRY": "₺",
    "GBP": "£",
}

STAY_LABELS_AR = {
    "short_term": "إقامة يومية وشهرية",
    "long_term": "إيجار شهري وسنوي مفروش",
    "unfurnished": "إيجار طويل الأمد",
}

PERIOD_LABELS_AR = {
    "night": "لليلة",
    "month": "شهرياً",
}

DISTRICT_AR: dict[str, str] = {
    "beyoğlu": "بيوغلو",
    "beyoglu": "بيوغلو",
    "şişli": "شيشلي",
    "sisli": "شيشلي",
    "bağcılar": "باغجلار",
    "bagcilar": "باغجلار",
    "başakşehir": "باشاك شهير",
    "basaksehir": "باشاك شهير",
    "kağıthane": "كاغت هانة",
    "kagithane": "كاغت هانة",
    "beylikdüzü": "بيليك دوزو",
    "beylikduzu": "بيليك دوزو",
    "eyüpsultan": "أيوب سلطان",
    "eyupsultan": "أيوب سلطان",
    "avcılar": "أفجلار",
    "avcilar": "أفجلار",
    "büyükçekmece": "بيوك شكمجة",
    "buyukcekmece": "بيوك شكمجة",
    "küçükçekmece": "كوتشوك شكمجة",
    "kucukcekmece": "كوتشوك شكمجة",
    "beşiktaş": "بشكتاش",
    "besiktas": "بشكتاش",
    "fatih": "الفاتح",
    "kadıköy": "كاديكوي",
    "kadikoy": "كاديكوي",
    "üsküdar": "أسكودار",
    "uskudar": "أسكودار",
    "sarıyer": "ساريير",
    "sariyer": "ساريير",
    "esenyurt": "إسنيورت",
    "bahçelievler": "بهتشلي إيفلر",
    "bahcelievler": "بهتشلي إيفلر",
    "bakırköy": "بكركوي",
    "bakirkoy": "بكركوي",
    "zeytinburnu": "زيتون بورنو",
    "ataşehir": "أتاشهير",
    "atasehir": "أتاشهير",
    "maltepe": "مالتيبي",
    "kartal": "كارتال",
    "pendik": "بنديك",
    "gaziosmanpaşa": "غازي عثمان باشا",
    "bayrampaşa": "بايرام باشا",
    "esenler": "إسنلر",
    "güngören": "غونغورين",
    "sultangazi": "سلطان غازي",
    "ümraniye": "عمرانية",
    "umraniye": "عمرانية",
    "istanbul": "إسطنبول",
}

DEFAULT_CTA_AR = "📩 تواصل معنا عبر الرسائل الخاصة لمعرفة التوفر والتفاصيل والحجز!"

_BRAND_PATTERNS = [
    re.compile(r"https?://\S+", re.I),
    re.compile(r"\bwww\.\S+", re.I),
    re.compile(r"\bstay\s*with\s*indigo\b", re.I),
    re.compile(r"\bstaywithindigo(?:\.com)?\b", re.I),
    re.compile(r"\bindigo\s+property\s+management\b", re.I),
    re.compile(r"\bindigo\s+turkey\b", re.I),
    re.compile(r"\bmanaged\s+by\s+indigo\b", re.I),
    re.compile(r"\bindigo'?s?\b", re.I),
    re.compile(r"ستاي\s*ويذ\s*[إاأ]ندي[غج]و"),
    re.compile(r"(?:شركة\s*)?[إاأ]ندي[غج]و"),
]


def strip_source_branding(text: str) -> str:
    """Remove any URLs or English/Arabic mentions of the source website or company."""
    cleaned = text
    for pattern in _BRAND_PATTERNS:
        cleaned = pattern.sub("", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\s+([,.;:!?،؛])", r"\1", cleaned)
    cleaned = re.sub(r"\s*[-–—|•]\s*$", "", cleaned)
    return cleaned.strip()


def _has_arabic(text: str) -> bool:
    return bool(re.search(r"[\u0600-\u06FF]", text))


def _ensure_arabic(text: str, fallback: str = "") -> str:
    """Translate English-only scraped text to Arabic via free Google Translate endpoint."""
    cleaned = strip_source_branding(text)
    if not cleaned:
        return fallback
    if _has_arabic(cleaned):
        return cleaned
    try:
        query = urllib.parse.urlencode(
            {"client": "gtx", "sl": "auto", "tl": "ar", "dt": "t", "q": cleaned}
        )
        req = urllib.request.Request(
            f"https://translate.googleapis.com/translate_a/single?{query}",
            headers={"User-Agent": "Mozilla/5.0"},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        translated = "".join(part[0] for part in data[0] if part and part[0])
        translated = strip_source_branding(translated)
        if _has_arabic(translated):
            return translated
    except Exception:
        pass
    return fallback


def _localize_city(city: str) -> str:
    cleaned = strip_source_branding(city)
    if not cleaned:
        return "إسطنبول"
    return DISTRICT_AR.get(cleaned.lower(), cleaned)


def _arabic_hashtag(text: str) -> str:
    cleaned = re.sub(r"[^\u0600-\u06FFa-zA-Z0-9\s]+", "", text).strip()
    cleaned = re.sub(r"\s+", "_", cleaned)
    return f"#{cleaned}" if cleaned else ""


def _format_price_ar(apt: dict[str, Any]) -> str | None:
    price = apt.get("price")
    if not price:
        return None
    currency = str(apt.get("currency") or "USD").upper()
    symbol = CURRENCY_SYMBOLS.get(currency, f"{currency} ")
    period_key = str(apt.get("price_period") or "night")
    period_ar = PERIOD_LABELS_AR.get(period_key, "لليلة")
    try:
        price_str = f"{int(round(float(price))):,}"
    except (TypeError, ValueError):
        price_str = str(price)
    return f"ابتداءً من {symbol}{price_str} {period_ar}"


def _build_specs_ar(apt: dict[str, Any]) -> list[str]:
    specs: list[str] = []
    bedrooms = apt.get("bedrooms")
    if bedrooms is not None:
        if bedrooms == 0:
            specs.append("استوديو")
        elif bedrooms == 1:
            specs.append("غرفة نوم واحدة")
        elif bedrooms == 2:
            specs.append("غرفتا نوم")
        else:
            specs.append(f"{bedrooms} غرف نوم")

    beds = apt.get("beds")
    if beds:
        if beds == 1:
            specs.append("سرير واحد")
        elif beds == 2:
            specs.append("سريران")
        else:
            specs.append(f"{beds} أسرّة")

    bathrooms = apt.get("bathrooms")
    if bathrooms:
        if bathrooms == 1:
            specs.append("حمام واحد")
        elif bathrooms == 2:
            specs.append("حمامان")
        else:
            specs.append(f"{bathrooms} حمامات")

    guests = apt.get("max_guests")
    if guests:
        specs.append(f"حتى {guests} ضيوف")

    area = apt.get("area_sqm")
    if area:
        specs.append(f"{area} م²")

    return specs


def _build_summary_ar(apt: dict[str, Any], max_len: int = 280) -> str:
    title_norm = " ".join(str(apt.get("title") or "").lower().split())
    text = strip_source_branding(str(apt.get("short_summary") or ""))
    if not text or " ".join(text.lower().split()) == title_norm:
        raw = str(apt.get("summary") or "").strip()
        first_para = raw.split("\n\n")[0].replace("\n", " ").strip()
        text = strip_source_branding(" ".join(first_para.split()))
    if " ".join(text.lower().split()) == title_norm:
        return ""
    text = _ensure_arabic(text, fallback="")
    if len(text) > max_len:
        text = text[: max_len - 1].rsplit(" ", 1)[0].rstrip(".,;:،؛") + "…"
    return text


def _build_hashtags_ar(apt: dict[str, Any]) -> list[str]:
    city_ar = _localize_city(str(apt.get("city") or "إسطنبول"))
    model_type = str(apt.get("model_type") or "short_term")

    tags = [
        "#شقق_اسطنبول",
        "#شقق_مفروشة_اسطنبول",
        "#شقق_للايجار_في_اسطنبول",
        "#عقارات_اسطنبول",
    ]
    district_tag = _arabic_hashtag(city_ar)
    if district_tag and district_tag not in ("#إسطنبول", "#اسطنبول"):
        tags.append(district_tag)
        tags.append(f"{district_tag}_اسطنبول")

    if model_type == "short_term":
        tags.extend(["#السياحة_في_اسطنبول", "#ايجار_يومي_اسطنبول", "#سياحة_تركيا"])
    else:
        tags.extend(["#ايجار_شهري_اسطنبول", "#ايجار_سنوي_اسطنبول", "#السكن_في_اسطنبول"])

    tags.extend(["#اسطنبول", "#تركيا"])

    seen: set[str] = set()
    unique: list[str] = []
    for tag in tags:
        if tag and tag not in seen:
            seen.add(tag)
            unique.append(tag)
    return unique[:12]


def build_caption(apt: dict[str, Any], platform: str = "instagram") -> str:
    """Build a brand-neutral, link-free Arabic caption for Instagram or Facebook."""
    city_ar = _localize_city(str(apt.get("city") or "إسطنبول"))
    fallback_title = f"شقة مفروشة للإيجار في {city_ar}" if city_ar != "إسطنبول" else "شقة مفروشة للإيجار في إسطنبول"
    title = _ensure_arabic(str(apt.get("title") or ""), fallback=fallback_title)
    model_type = str(apt.get("model_type") or "short_term")
    stay_label = STAY_LABELS_AR.get(model_type, "شقة مفروشة")
    price_line = _format_price_ar(apt)
    specs = _build_specs_ar(apt)
    summary = _build_summary_ar(apt)
    cta = os.environ.get("POST_CTA", DEFAULT_CTA_AR).strip() or DEFAULT_CTA_AR
    hashtags = " ".join(_build_hashtags_ar(apt))

    location_line = f"📍 {city_ar}، إسطنبول • {stay_label}" if city_ar != "إسطنبول" else f"📍 إسطنبول • {stay_label}"

    lines: list[str] = [
        f"✨ {title}",
        location_line,
    ]

    if specs:
        lines.append(f"🛏️ {' • '.join(specs)}")
    if price_line:
        lines.append(f"💰 {price_line}")

    if summary:
        lines.append("")
        lines.append(summary)

    lines.append("")
    lines.append(cta)
    lines.append("")
    lines.append(hashtags)

    caption = "\n".join(lines).strip()
    if len(caption) > 2200:
        caption = caption[:2199] + "…"
    return caption
