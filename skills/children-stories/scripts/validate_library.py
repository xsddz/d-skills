#!/usr/bin/env python3
"""Read-only, fail-closed validator for a children-stories library.

Data files inside <library_dir>:
- library.json: library metadata & target audience profile
- sources.json: verified public-domain / open-license source editions
- stories.json: permanent deduplication ledger (done / in_progress / skipped)

This script never creates, modifies, or deletes any file inside the library.

Exit codes: 0 ok, 1 state/JSON/config error, 2 missing/stale files or unreachable remote URL.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any, Optional

USER_AGENT = "children-stories-validator/2.0 (+source-validation)"
SKILL_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = SKILL_DIR / "config.json"

ALLOWED_CONFIG_KEYS = {"library_dir"}
BUILTIN_PROFILES = {"prenatal", "toddler", "preschool", "early-reader", "custom"}
ALLOWED_STATUSES = {"done", "in_progress", "skipped"}
ALLOWED_SKIP_REASONS = {"license_unclear", "incomplete_text", "unsuitable_for_audience"}


class StateError(ValueError):
    """Raised when library state is missing, malformed, or inconsistent."""


# ---------------------------------------------------------------- config

def load_config(cli_path: Optional[str]) -> tuple[dict[str, Any], Optional[Path]]:
    """--config <file> > <skill>/config.json (written during first-use setup) > none."""
    if cli_path:
        path = Path(cli_path).expanduser()
        if not path.is_file():
            raise StateError(f"config file not found: {path}")
    elif CONFIG_PATH.is_file():
        path = CONFIG_PATH
    else:
        return {}, None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise StateError(f"invalid config file {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise StateError(f"config file {path} must contain a JSON object")
    unknown = sorted(set(data.keys()) - ALLOWED_CONFIG_KEYS)
    if unknown:
        raise StateError(f"unknown key(s) in {path}: {unknown} (allowed: {sorted(ALLOWED_CONFIG_KEYS)})")
    return data, path


def resolve_library_dir(cli_dir: Optional[str], config: dict[str, Any]) -> Path:
    raw = cli_dir or config.get("library_dir")
    if not raw:
        raise StateError(
            "library directory not specified; pass --library-dir or complete first-use setup "
            "(write library_dir into the skill's config.json)"
        )
    return Path(str(raw)).expanduser().resolve()


# ---------------------------------------------------------------- validators

def load_json(path: Path) -> Any:
    if not path.is_file():
        raise StateError(f"missing required file: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except UnicodeDecodeError as exc:
        raise StateError(f"file is not valid UTF-8: {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise StateError(f"invalid JSON: {path}:{exc.lineno}:{exc.colno}: {exc.msg}") from exc


def nonempty_string(value: Any, field: str, location: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise StateError(f"{location}.{field} must be a non-empty string")
    return value.strip()


def validate_library_meta(path: Path) -> tuple[dict[str, Any], list[str]]:
    data = load_json(path)
    if not isinstance(data, dict):
        raise StateError("library.json must be an object")
    profile = nonempty_string(data.get("audience_profile"), "audience_profile", "library.json")
    if profile not in BUILTIN_PROFILES:
        raise StateError(f"library.json.audience_profile must be one of {sorted(BUILTIN_PROFILES)}, got {profile!r}")
    warnings: list[str] = []
    if profile == "custom" and not (isinstance(data.get("audience_notes"), str) and data["audience_notes"].strip()):
        warnings.append("library.json uses audience_profile='custom' without non-empty audience_notes")
    return data, warnings


def validate_sources(data: Any) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    if not isinstance(data, dict):
        raise StateError("sources.json must be an object")
    sources = data.get("sources")
    if not isinstance(sources, list) or not sources:
        raise StateError("sources.json.sources must be a non-empty array")

    by_id: dict[str, dict[str, Any]] = {}
    required = ("id", "title", "source_name", "catalog_url", "text_url", "language", "license", "status")
    for index, source in enumerate(sources):
        location = f"sources.json.sources[{index}]"
        if not isinstance(source, dict):
            raise StateError(f"{location} must be an object")
        for field in required:
            nonempty_string(source.get(field), field, location)
        source_id = nonempty_string(source.get("id"), "id", location)
        if source_id in by_id:
            raise StateError(f"duplicate source id: {source_id}")
        if nonempty_string(source.get("status"), "status", location) != "verified_source":
            raise StateError(f"{location}.status must be verified_source before collection")
        by_id[source_id] = source
    return sources, by_id


def validate_stories(
    data: Any, sources_by_id: dict[str, dict[str, Any]]
) -> tuple[dict[str, dict[str, Any]], set[str]]:
    if not isinstance(data, dict):
        raise StateError("stories.json must be an object keyed by story id")

    story_keys: set[str] = set()
    for map_key, item in data.items():
        location = f"stories.json[{map_key!r}]"
        if not isinstance(item, dict):
            raise StateError(f"{location} must be an object")
        item_id = nonempty_string(item.get("id"), "id", location)
        if item_id != map_key:
            raise StateError(f"{location}.id must equal its stories.json key")
        source_id = nonempty_string(item.get("source_id"), "source_id", location)
        if source_id not in sources_by_id:
            raise StateError(f"{location} refers to unknown source_id {source_id!r}")
        story_key = nonempty_string(item.get("story_key"), "story_key", location)
        if not story_key.startswith(f"{source_id}::"):
            raise StateError(f"{location}.story_key must start with {source_id!r} followed by '::'")
        if story_key in story_keys:
            raise StateError(f"duplicate story_key: {story_key}")
        nonempty_string(item.get("title"), "title", location)
        status = nonempty_string(item.get("status"), "status", location)
        if status not in ALLOWED_STATUSES:
            raise StateError(f"{location}.status must be one of {sorted(ALLOWED_STATUSES)}, got {status!r}")
        if status == "skipped":
            skip_reason = nonempty_string(item.get("skip_reason"), "skip_reason", location)
            if skip_reason not in ALLOWED_SKIP_REASONS:
                raise StateError(
                    f"{location}.skip_reason must be one of {sorted(ALLOWED_SKIP_REASONS)}, got {skip_reason!r}"
                )
            nonempty_string(item.get("reason"), "reason", location)
        story_keys.add(story_key)
    return data, story_keys


def _is_chinese_language(lang: str) -> bool:
    code = (lang or "").strip().lower()
    return code == "zh" or code.startswith("zh-") or code.startswith("zh_")


def check_story_files(
    base: Path, stories: dict[str, dict[str, Any]], sources_by_id: dict[str, dict[str, Any]]
) -> list[str]:
    """Verify content files match ledger status and stay inside base."""
    problems: list[str] = []
    for story_id, item in stories.items():
        status = str(item.get("status", ""))
        if status == "skipped":
            for field in ("raw_path", "translation_path", "adapted_path"):
                if item.get(field):
                    problems.append(f"{story_id} (skipped) must not retain {field}: {item[field]}")
            for folder in ("raw", "adapted"):
                subdir = base / folder
                if subdir.is_dir():
                    for leftover in sorted(subdir.glob(f"{story_id}.*")):
                        problems.append(
                            f"{story_id} (skipped) still has leftover file on disk: {leftover.relative_to(base)}"
                        )
            continue

        if status == "done":
            source_lang = str(item.get("source_language") or sources_by_id[item["source_id"]].get("language") or "")
            required_fields = ["raw_path", "adapted_path"]
            if not _is_chinese_language(source_lang):
                required_fields.append("translation_path")
            for req_field in required_fields:
                if not item.get(req_field):
                    problems.append(f"{story_id} (done) is missing required {req_field}")

        for field in ("raw_path", "translation_path", "adapted_path"):
            rel = item.get(field)
            if not rel:
                continue
            target = (base / str(rel)).resolve()
            try:
                target.relative_to(base)
            except ValueError:
                problems.append(f"{story_id}.{field} escapes library dir: {rel}")
                continue
            if not target.is_file():
                problems.append(f"{story_id}.{field} not found: {rel}")
    return problems


def _is_loopback(url: str) -> bool:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if host in ("localhost", "127.0.0.1", "::1"):
        return True
    try:
        return bool(host) and ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def check_url(url: str, timeout: int) -> tuple[bool, str]:
    headers_attempts = (
        {"User-Agent": USER_AGENT, "Range": "bytes=0-1023"},
        {"User-Agent": USER_AGENT},
    )
    opener = (
        urllib.request.build_opener(urllib.request.ProxyHandler({}))
        if _is_loopback(url)
        else urllib.request.build_opener()
    )
    last_detail = ""
    for index, headers in enumerate(headers_attempts):
        request = urllib.request.Request(url, headers=headers)
        try:
            with opener.open(request, timeout=timeout) as response:
                status = getattr(response, "status", 200)
                if not 200 <= status < 400:
                    return False, f"HTTP {status}"
                response.read(1024)
                return True, f"HTTP {status}"
        except urllib.error.HTTPError as exc:
            last_detail = f"HTTP {exc.code}: {exc.reason}"
            if exc.code == 416 and index == 0:
                continue
            return False, last_detail
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return False, str(exc)
    return False, last_detail


# ---------------------------------------------------------------- summary

def source_statistics(
    sources: list[dict[str, Any]], stories: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    done_counts = Counter(str(item["source_id"]) for item in stories.values() if item.get("status") == "done")
    total_counts = Counter(str(item["source_id"]) for item in stories.values())
    stats: list[dict[str, Any]] = []
    for order, source in enumerate(sources):
        source_id = str(source["id"])
        stats.append({
            "source_id": source_id,
            "title": source["title"],
            "done": done_counts[source_id],
            "total_recorded": total_counts[source_id],
            "order": order,
        })
    return stats


def build_summary(sources: list[dict[str, Any]], stories: dict[str, dict[str, Any]]) -> dict[str, int]:
    counts = Counter(str(item.get("status", "")) for item in stories.values())
    return {
        "verified_sources": len(sources),
        "total_stories": len(stories),
        "done": counts["done"],
        "in_progress": counts["in_progress"],
        "skipped": counts["skipped"],
    }


def list_in_progress(stories: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    items = [
        {
            "id": item["id"],
            "story_key": item["story_key"],
            "title": item.get("title", ""),
            "source_id": item["source_id"],
        }
        for item in stories.values()
        if item.get("status") == "in_progress"
    ]
    items.sort(key=lambda item: item["id"])
    return items


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Validate a children-stories library (read-only, fail-closed).",
        epilog="Exit codes: 0 ok, 1 state/JSON/config error, 2 missing/stale files or unreachable remote URL.",
    )
    parser.add_argument("--library-dir", help="path to the story library directory")
    parser.add_argument("--config", help="config.json path (default: <skill>/config.json written during first-use setup)")
    parser.add_argument("--check-files", action="store_true", help="verify raw/translation/adapted files match stories.json")
    parser.add_argument("--check-remote", action="store_true", help="check each source catalog/metadata/text endpoint")
    parser.add_argument("--timeout", type=int, default=25, help="HTTP timeout in seconds for --check-remote (default: 25)")
    args = parser.parse_args()

    try:
        config, config_path = load_config(args.config)
        base = resolve_library_dir(args.library_dir, config)
        if not base.is_dir():
            raise StateError(f"library directory does not exist: {base}")

        library_meta, warnings = validate_library_meta(base / "library.json")
        sources_path = base / "sources.json"
        stories_path = base / "stories.json"

        sources, sources_by_id = validate_sources(load_json(sources_path))
        stories, story_keys = validate_stories(load_json(stories_path), sources_by_id)

        stats = source_statistics(sources, stories)
        summary = build_summary(sources, stories)
        in_progress = list_in_progress(stories)
        next_source = min(stats, key=lambda item: (int(item["total_recorded"]), int(item["order"]))) if stats else None

        errors: list[str] = []
        if args.check_files:
            errors.extend(check_story_files(base, stories, sources_by_id))

        remote_checks: list[dict[str, Any]] = []
        if args.check_remote:
            for source in sources:
                seen_urls: set[str] = set()
                for field in ("catalog_url", "metadata_url", "text_url"):
                    url = source.get(field)
                    if not url or str(url) in seen_urls:
                        continue
                    seen_urls.add(str(url))
                    ok, detail = check_url(str(url), args.timeout)
                    remote_checks.append({
                        "source_id": source["id"],
                        "endpoint": field,
                        "url": url,
                        "ok": ok,
                        "detail": detail,
                    })
                    if not ok:
                        errors.append(f"{source['id']} {field}: {detail}")

        result = {
            "library_dir": str(base),
            "config_file": str(config_path) if config_path else None,
            "audience_profile": library_meta.get("audience_profile"),
            "files": {
                "library": str(base / "library.json"),
                "sources": str(sources_path),
                "stories": str(stories_path),
            },
            "summary": summary,
            "known_story_keys": len(story_keys),
            "in_progress_stories": in_progress,
            "next_source_to_inspect": next_source,
            "source_stats": stats,
            "remote_checks": remote_checks,
            "warnings": warnings,
            "errors": errors,
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2 if errors else 0
    except StateError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
