#!/usr/bin/env python3
"""Audit ordinary FxTwitter posts and verify image/GIF/video media.

The tool performs deterministic source/media inspection only. It does not generate
Markdown, rewrite post text, intentionally download full videos, or analyze media
content.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

RESOLUTION_RE = re.compile(r"/(\d{2,5})x(\d{2,5})/")
MEDIA_PAGE_RE = re.compile(
    r"https?://(?:www\.)?(?:x|twitter)\.com/[^\s/]+/status/\d+/(?:photo|video)/\d+",
    re.IGNORECASE,
)
IMAGE_TYPES = {"photo", "image", "mosaic_photo"}
GIF_TYPES = {"gif", "animated_gif"}
VIDEO_TYPES = {"video"}


def load_payload(path: str) -> dict[str, Any]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read FxTwitter JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("FxTwitter payload must be a JSON object")
    return data


def get_tweet(payload: dict[str, Any]) -> dict[str, Any]:
    tweet = payload.get("tweet", payload)
    if not isinstance(tweet, dict):
        raise ValueError("payload does not contain a tweet object")
    if not tweet.get("id"):
        raise ValueError("tweet.id is missing")
    return tweet


def canonical_text(tweet: dict[str, Any]) -> str:
    """Prefer expanded tweet.text; use raw_text only as a compatibility fallback."""
    text = tweet.get("text")
    if isinstance(text, str) and text.strip():
        return text
    raw = tweet.get("raw_text")
    if isinstance(raw, str) and raw.strip():
        return raw
    if isinstance(raw, dict):
        raw_value = raw.get("text")
        if isinstance(raw_value, str) and raw_value.strip():
            return raw_value
    return ""


def normalized_media_type(item: dict[str, Any]) -> str:
    media_type = str(item.get("type") or "").lower()
    if media_type in IMAGE_TYPES:
        return "image"
    if media_type in GIF_TYPES:
        return "gif"
    if media_type in VIDEO_TYPES:
        return "video"
    return "unknown"


def media_items(tweet: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    warnings: list[str] = []
    media = tweet.get("media") or {}
    if not isinstance(media, dict):
        return [], ["tweet.media is not an object"]

    all_media = media.get("all")
    if all_media is not None and not isinstance(all_media, list):
        return [], ["tweet.media.all is not a list"]

    populated_groups = []
    grouped_items = []
    for key in ("photos", "images", "gifs", "videos"):
        values = media.get(key)
        if values is None:
            continue
        if not isinstance(values, list):
            warnings.append(f"tweet.media.{key} is not a list")
            continue
        if values:
            populated_groups.append(key)
            grouped_items.extend(values)

    if isinstance(all_media, list) and all_media:
        source_items = all_media
    elif isinstance(all_media, list) and grouped_items:
        source_items = grouped_items
        warnings.append("tweet.media.all is empty while grouped media exists")
        if len(populated_groups) > 1:
            warnings.append(
                "cross-type source order cannot be verified from grouped media"
            )
    else:
        source_items = grouped_items
        if len(populated_groups) > 1:
            warnings.append(
                "tweet.media.all is missing; cross-type source order cannot be verified"
            )

    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(source_items):
        if not isinstance(item, dict):
            warnings.append(f"media[{index}] is not an object")
            continue
        kind = normalized_media_type(item)
        if kind == "unknown":
            warnings.append(f"media[{index}] has unknown type {item.get('type')!r}")
            continue
        identity = str(item.get("id") or item.get("url") or f"index:{index}")
        if identity in seen:
            continue
        seen.add(identity)
        result.append(item)
    return result, warnings


def resolution_from_url(url: str) -> tuple[int, int]:
    match = RESOLUTION_RE.search(url)
    if not match:
        return 0, 0
    return int(match.group(1)), int(match.group(2))


def mp4_candidates(media: dict[str, Any]) -> list[dict[str, Any]]:
    raw: list[dict[str, Any]] = []
    for key in ("variants", "formats"):
        values = media.get(key) or []
        if isinstance(values, list):
            raw.extend(item for item in values if isinstance(item, dict))

    transcode = media.get("transcode_url")
    if isinstance(transcode, str) and transcode:
        raw.append(
            {
                "url": transcode,
                "content_type": "video/mp4",
                "container": "mp4",
                "bitrate": media.get("bitrate", 0),
                "width": media.get("width", 0),
                "height": media.get("height", 0),
            }
        )

    direct = media.get("url")
    if isinstance(direct, str) and direct:
        raw.append(
            {
                "url": direct,
                "content_type": media.get("format"),
                "container": "mp4" if media.get("format") == "video/mp4" else None,
                "bitrate": media.get("bitrate", 0),
                "width": media.get("width", 0),
                "height": media.get("height", 0),
            }
        )

    seen: set[str] = set()
    candidates: list[dict[str, Any]] = []
    for item in raw:
        url = item.get("url")
        if not isinstance(url, str) or not url or url in seen:
            continue
        content_type = str(item.get("content_type") or item.get("format") or "")
        container = str(item.get("container") or "")
        if content_type != "video/mp4" and container != "mp4" and ".mp4" not in url:
            continue
        seen.add(url)
        parsed_width, parsed_height = resolution_from_url(url)
        width = int(item.get("width") or parsed_width or 0)
        height = int(item.get("height") or parsed_height or 0)
        bitrate = int(item.get("bitrate") or 0)
        candidates.append(
            {
                "url": url,
                "content_type": "video/mp4",
                "width": width,
                "height": height,
                "bitrate": bitrate,
            }
        )

    candidates.sort(
        key=lambda item: (
            item["width"] * item["height"],
            item["bitrate"],
            item["width"],
            item["height"],
        ),
        reverse=True,
    )
    return candidates


def original_media_pages(
    tweet: dict[str, Any], items: list[dict[str, Any]]
) -> list[str]:
    """Return only media-page URLs explicitly present in the expanded post text."""
    text = canonical_text(tweet)
    found = list(dict.fromkeys(MEDIA_PAGE_RE.findall(text)))
    pages: list[str] = []
    unused = found.copy()

    for item in items:
        kind = normalized_media_type(item)
        page_kind = "photo" if kind == "image" else "video"
        matching = [url for url in unused if f"/{page_kind}/" in url.lower()]
        if matching:
            selected = matching[0]
            unused.remove(selected)
            pages.append(selected)
        else:
            pages.append("")
    return pages


def publisher_summary(media: dict[str, Any]) -> dict[str, Any] | None:
    publisher = media.get("publisher")
    if not isinstance(publisher, dict):
        return None
    return {
        "name": publisher.get("name"),
        "screen_name": publisher.get("screen_name"),
        "url": publisher.get("url"),
        "id": publisher.get("id"),
    }


def audit(payload: dict[str, Any]) -> dict[str, Any]:
    tweet = get_tweet(payload)
    items, warnings = media_items(tweet)
    if tweet.get("article") is not None:
        warnings.append("tweet.article exists; use the X Article parser instead")
    if not canonical_text(tweet):
        warnings.append("tweet text is missing")

    pages = original_media_pages(tweet, items)
    media_summary: list[dict[str, Any]] = []
    for index, item in enumerate(items):
        kind = normalized_media_type(item)
        summary: dict[str, Any] = {
            "index": index + 1,
            "type": kind,
            "source_type": item.get("type"),
            "id": item.get("id"),
            "url": item.get("url"),
            "width": item.get("width"),
            "height": item.get("height"),
            "alt_text": item.get("altText") or item.get("alt_text"),
            "thumbnail_url": item.get("thumbnail_url"),
            "publisher": publisher_summary(item),
            "original_media_page": pages[index],
        }
        if kind in {"gif", "video"}:
            candidates = mp4_candidates(item)
            summary["duration"] = item.get("duration")
            summary["mp4_candidates"] = candidates
            if not candidates:
                warnings.append(f"media[{index}] {kind} has no MP4 candidates")
        elif kind == "image":
            url = item.get("url")
            if not isinstance(url, str) or not url:
                warnings.append(f"media[{index}] image URL is missing")
        media_summary.append(summary)

    author_value = tweet.get("author")
    author: dict[str, Any] = author_value if isinstance(author_value, dict) else {}
    return {
        "tweet_id": str(tweet.get("id")),
        "tweet_url": tweet.get("url"),
        "is_article": tweet.get("article") is not None,
        "text": canonical_text(tweet),
        "created_at": tweet.get("created_at"),
        "lang": tweet.get("lang"),
        "author": {
            "name": author.get("name"),
            "screen_name": author.get("screen_name"),
            "id": author.get("id"),
        },
        "media_count": len(media_summary),
        "image_count": sum(item["type"] == "image" for item in media_summary),
        "gif_count": sum(item["type"] == "gif" for item in media_summary),
        "video_count": sum(item["type"] == "video" for item in media_summary),
        "media": media_summary,
        "images": [item for item in media_summary if item["type"] == "image"],
        "gifs": [item for item in media_summary if item["type"] == "gif"],
        "videos": [item for item in media_summary if item["type"] == "video"],
        "warnings": warnings,
    }


def curl_content_type(
    url: str, timeout: int, expected_prefix: str
) -> tuple[bool, str, str]:
    commands = [
        ["curl", "-fsSIL", "--max-time", str(timeout), url],
        [
            "curl",
            "-fsSL",
            "--range",
            "0-0",
            "-D",
            "-",
            "-o",
            "/dev/null",
            "--max-time",
            str(timeout),
            url,
        ],
    ]
    last_error = ""
    for command in commands:
        try:
            proc = subprocess.run(command, capture_output=True, text=True, check=False)
        except OSError as exc:
            return False, "", str(exc)
        if proc.returncode != 0:
            last_error = (proc.stderr or proc.stdout).strip()
            continue
        content_type = ""
        for line in proc.stdout.splitlines():
            if line.lower().startswith("content-type:"):
                content_type = line.split(":", 1)[1].strip().split(";", 1)[0].lower()
        if content_type.startswith(expected_prefix):
            return True, content_type, ""
        last_error = f"unexpected content type: {content_type or 'missing'}"
    return False, "", last_error


def ffprobe_video(url: str, timeout: int) -> tuple[bool, dict[str, Any], str]:
    command = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=codec_name,width,height",
        "-show_entries",
        "format=duration,format_name",
        "-of",
        "json",
        url,
    ]
    try:
        proc = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, {}, str(exc)
    if proc.returncode != 0:
        return False, {}, (proc.stderr or proc.stdout).strip()
    try:
        data = json.loads(proc.stdout)
        stream = (data.get("streams") or [{}])[0]
        fmt = data.get("format") or {}
        width = int(stream.get("width") or 0)
        height = int(stream.get("height") or 0)
        duration = float(fmt.get("duration") or 0)
    except (ValueError, TypeError, json.JSONDecodeError, IndexError) as exc:
        return False, {}, f"invalid ffprobe output: {exc}"
    if width <= 0 or height <= 0 or duration <= 0:
        return False, {}, "ffprobe did not return positive width, height, and duration"
    return (
        True,
        {
            "codec_name": stream.get("codec_name"),
            "width": width,
            "height": height,
            "duration": duration,
            "format_name": fmt.get("format_name"),
        },
        "",
    )


def check_media(payload: dict[str, Any], timeout: int) -> dict[str, Any]:
    summary = audit(payload)
    checked_media: list[dict[str, Any]] = []
    failures = False

    for media in summary["media"]:
        kind = media["type"]
        checked: dict[str, Any] = {
            "index": media["index"],
            "type": kind,
            "original_media_page": media["original_media_page"],
            "thumbnail_url": media["thumbnail_url"],
            "alt_text": media["alt_text"],
            "publisher": media["publisher"],
            "selected": None,
            "attempts": [],
        }
        if kind == "image":
            url = media["url"]
            ok = False
            content_type = ""
            error = "image URL is missing"
            if isinstance(url, str) and url:
                ok, content_type, error = curl_content_type(url, timeout, "image/")
            attempt = {
                "url": url,
                "http_ok": ok,
                "content_type": content_type,
                "width": media["width"],
                "height": media["height"],
                "error": error,
            }
            checked["attempts"].append(attempt)
            if ok:
                checked["selected"] = attempt
            else:
                failures = True
        else:
            for candidate in media.get("mp4_candidates", []):
                http_ok, content_type, http_error = curl_content_type(
                    candidate["url"], timeout, "video/"
                )
                probe_ok = False
                probe: dict[str, Any] = {}
                probe_error = ""
                if http_ok:
                    probe_ok, probe, probe_error = ffprobe_video(
                        candidate["url"], timeout
                    )
                attempt = {
                    **candidate,
                    "http_ok": http_ok,
                    "content_type": content_type or candidate["content_type"],
                    "ffprobe_ok": probe_ok,
                    "probe": probe,
                    "error": http_error or probe_error,
                }
                checked["attempts"].append(attempt)
                if http_ok and probe_ok:
                    checked["selected"] = attempt
                    break
            if checked["selected"] is None:
                failures = True
        checked_media.append(checked)

    return {
        "tweet_id": summary["tweet_id"],
        "tweet_url": summary["tweet_url"],
        "media_count": summary["media_count"],
        "image_count": summary["image_count"],
        "gif_count": summary["gif_count"],
        "video_count": summary["video_count"],
        "media": checked_media,
        "images": [item for item in checked_media if item["type"] == "image"],
        "gifs": [item for item in checked_media if item["type"] == "gif"],
        "videos": [item for item in checked_media if item["type"] == "video"],
        "warnings": summary["warnings"],
        "ok": (
            not failures
            and summary["media_count"] > 0
            and not summary["warnings"]
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="Exit codes: 0 ok, 1 warnings or media check failure, 2 invalid JSON or arguments.",
    )
    parser.add_argument("json_file", help="FxTwitter JSON file")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--audit", action="store_true", help="audit post and list media")
    mode.add_argument(
        "--check-media",
        action="store_true",
        help="verify images and select playable GIF/video MP4 sources",
    )
    parser.add_argument("--timeout", type=int, default=45)
    args = parser.parse_args()

    try:
        payload = load_payload(args.json_file)
        result = check_media(payload, args.timeout) if args.check_media else audit(payload)
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 2

    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.audit:
        return 1 if result["warnings"] else 0
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
