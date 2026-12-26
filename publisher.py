#!/usr/bin/env python3
"""Free Meta Graph API multi-image carousel publisher for Facebook Pages and Instagram."""

from __future__ import annotations

import json
import mimetypes
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

GRAPH_API_VERSION = "v21.0"
GRAPH_BASE = f"https://graph.facebook.com/{GRAPH_API_VERSION}"


class MetaAPIError(RuntimeError):
    """Raised when Meta Graph API returns an error."""


def _graph_request(
    path: str,
    params: dict[str, Any],
    method: str = "POST",
    timeout: int = 45,
) -> dict[str, Any]:
    url = f"{GRAPH_BASE}/{path.lstrip('/')}"
    encoded = urllib.parse.urlencode(params).encode("utf-8")

    if method.upper() == "GET":
        full_url = f"{url}?{encoded.decode('utf-8')}"
        req = urllib.request.Request(full_url, method="GET")
    else:
        req = urllib.request.Request(
            url,
            data=encoded,
            method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise MetaAPIError(f"Meta Graph API HTTP {exc.code} on {path}: {body}") from exc
    except urllib.error.URLError as exc:
        raise MetaAPIError(f"Meta Graph API network error on {path}: {exc}") from exc


def _graph_upload_file(
    path: str,
    fields: dict[str, str],
    file_field: str,
    file_path: Path,
    timeout: int = 60,
) -> dict[str, Any]:
    """Upload a local JPEG via multipart/form-data (used for Facebook Page unpublished photos)."""
    boundary = f"----AntigravityBoundary{uuid.uuid4().hex}"
    body = bytearray()

    for key, val in fields.items():
        body.extend(f"--{boundary}\r\n".encode("utf-8"))
        body.extend(f'Content-Disposition: form-data; name="{key}"\r\n\r\n'.encode("utf-8"))
        body.extend(f"{val}\r\n".encode("utf-8"))

    mime_type = mimetypes.guess_type(file_path.name)[0] or "image/jpeg"
    file_bytes = file_path.read_bytes()
    body.extend(f"--{boundary}\r\n".encode("utf-8"))
    body.extend(
        f'Content-Disposition: form-data; name="{file_field}"; filename="{file_path.name}"\r\n'.encode(
            "utf-8"
        )
    )
    body.extend(f"Content-Type: {mime_type}\r\n\r\n".encode("utf-8"))
    body.extend(file_bytes)
    body.extend(b"\r\n")
    body.extend(f"--{boundary}--\r\n".encode("utf-8"))

    url = f"{GRAPH_BASE}/{path.lstrip('/')}"
    req = urllib.request.Request(
        url,
        data=bytes(body),
        method="POST",
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise MetaAPIError(f"Meta Graph API HTTP {exc.code} on {path}: {err_body}") from exc
    except urllib.error.URLError as exc:
        raise MetaAPIError(f"Meta Graph API network error on {path}: {exc}") from exc


def _wait_for_ig_container(
    container_id: str,
    access_token: str,
    poll_interval_sec: int = 3,
    max_poll_attempts: int = 20,
) -> None:
    for _ in range(max_poll_attempts):
        status = _graph_request(
            str(container_id),
            {"fields": "status_code,status", "access_token": access_token},
            method="GET",
        )
        code = (status.get("status_code") or "").upper()
        if code in ("FINISHED", "PUBLISHED", ""):
            return
        if code in ("ERROR", "EXPIRED"):
            raise MetaAPIError(f"Instagram container {container_id} failed: {status}")
        time.sleep(poll_interval_sec)


def publish_facebook_album(
    page_id: str,
    access_token: str,
    image_paths: list[Path],
    caption: str,
    max_images: int = 20,
) -> dict[str, Any]:
    """Publish a multi-photo post (up to 20 local JPEGs) to a Facebook Page."""
    selected = image_paths[:max_images]
    if not selected:
        raise MetaAPIError("No images provided for Facebook post.")

    if len(selected) == 1:
        return _graph_upload_file(
            f"{page_id}/photos",
            {"caption": caption, "published": "true", "access_token": access_token},
            file_field="source",
            file_path=selected[0],
        )

    # Upload each image as an unpublished photo, then attach all to a single feed post
    media_ids: list[str] = []
    for path in selected:
        res = _graph_upload_file(
            f"{page_id}/photos",
            {"published": "false", "access_token": access_token},
            file_field="source",
            file_path=path,
        )
        if res.get("id"):
            media_ids.append(str(res["id"]))

    if not media_ids:
        raise MetaAPIError("Failed to upload any unpublished photos to Facebook.")

    params: dict[str, Any] = {
        "message": caption,
        "access_token": access_token,
    }
    for idx, fbid in enumerate(media_ids):
        params[f"attached_media[{idx}]"] = json.dumps({"media_fbid": fbid})

    result = _graph_request(f"{page_id}/feed", params, method="POST")
    result["photo_count"] = len(media_ids)
    return result


def publish_instagram_carousel(
    ig_user_id: str,
    access_token: str,
    public_image_urls: list[str],
    caption: str,
    max_images: int = 20,
) -> dict[str, Any]:
    """Publish a single photo or up-to-20-image carousel to Instagram Business/Creator.

    Automatically falls back to 10 carousel items if the account's Meta API tier
    rejects carousels with more than 10 children.
    """
    urls = public_image_urls[:max_images]
    if not urls:
        raise MetaAPIError("No public image URLs provided for Instagram post.")

    if len(urls) == 1:
        container = _graph_request(
            f"{ig_user_id}/media",
            {"image_url": urls[0], "caption": caption, "access_token": access_token},
            method="POST",
        )
        cid = str(container["id"])
        _wait_for_ig_container(cid, access_token)
        return _graph_request(
            f"{ig_user_id}/media_publish",
            {"creation_id": cid, "access_token": access_token},
            method="POST",
        )

    # Step 1: Create child containers (is_carousel_item=true)
    child_ids: list[str] = []
    for img_url in urls:
        child = _graph_request(
            f"{ig_user_id}/media",
            {
                "image_url": img_url,
                "is_carousel_item": "true",
                "access_token": access_token,
            },
            method="POST",
        )
        cid = child.get("id")
        if cid:
            _wait_for_ig_container(str(cid), access_token)
            child_ids.append(str(cid))

    if len(child_ids) < 2:
        raise MetaAPIError(f"Expected >= 2 carousel children, got {len(child_ids)}.")

    # Step 2: Create parent CAROUSEL container (try all up to 20; fallback to 10 if API caps at 10)
    try:
        carousel = _graph_request(
            f"{ig_user_id}/media",
            {
                "media_type": "CAROUSEL",
                "children": ",".join(child_ids),
                "caption": caption,
                "access_token": access_token,
            },
            method="POST",
        )
        published_count = len(child_ids)
    except MetaAPIError as exc:
        if len(child_ids) > 10:
            print(f"Meta rejected {len(child_ids)}-item carousel ({exc}); retrying with 10 items.")
            carousel = _graph_request(
                f"{ig_user_id}/media",
                {
                    "media_type": "CAROUSEL",
                    "children": ",".join(child_ids[:10]),
                    "caption": caption,
                    "access_token": access_token,
                },
                method="POST",
            )
            published_count = 10
        else:
            raise

    parent_id = str(carousel["id"])
    _wait_for_ig_container(parent_id, access_token)

    # Step 3: Publish carousel
    result = _graph_request(
        f"{ig_user_id}/media_publish",
        {"creation_id": parent_id, "access_token": access_token},
        method="POST",
    )
    result["photo_count"] = published_count
    return result
