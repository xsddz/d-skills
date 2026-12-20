#!/usr/bin/env python3
"""Read-only, fail-closed validator for a children-stories library.

Responsibilities of the data files:
- library.json: library metadata & default audience profile
- sources.json: verified public-domain / open-license source editions
- queue.json: story-level candidates waiting to be processed
- manifest.json: permanent ledger of all judged / processed stories

This script never scans broad bookshelves, invents candidates, or creates /
modifies / renames any file inside the library. Its JSON stdout is the only
derived report.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any, Optional

try:  # Python 3.11+
    import tomllib  # type: ignore[import-not-found]
except ModuleNotFoundError:  # pragma: no cover
    try:
        import tomli as tomllib  # type: ignore[no-redef]
    except ModuleNotFoundError:
        tomllib = None  # type: ignore[assignment]

USER_AGENT = "children-stories-validator/1.0 (+source-validation)"
SKILL_DIR = Path(__file__).resolve().parent.parent
CONFIG_ENV = "CHILDREN_STORIES_CONFIG"
LIBRARY_ENV = "CHILDREN_STORIES_LIBRARY"

ALLOWED_QUEUE_STATUSES = {"candidate", "fetch_failed"}
BUILTIN_PROFILES = {"prenatal", "toddler", "preschool", "early-reader", "custom"}
COMPLETED_MANIFEST_STATUSES = {"adaptation_verified", "reviewed"}
IN_PROGRESS_MANIFEST_STATUSES = {
    "license_verified",
    "raw_collected",
    "translated_draft",
    "translation_verified",
    "adaptation_eligible",
    "adapted_draft",
}
ALLOWED_MANIFEST_STATUSES = {
    "blocked_license_unclear",
    "blocked_incomplete_source_text",
    "blocked_unsuitable_for_audience",
    *IN_PROGRESS_MANIFEST_STATUSES,
    *COMPLETED_MANIFEST_STATUSES,
}


class StateError(ValueError):
    """Raised when library state is missing, malformed, or inconsistent."""


# ---------------------------------------------------------------- config

def _xdg_config_path() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".config"
    return base / "children-stories" / "config.toml"


def _parse_minimal_toml(text: str) -> dict[str, Any]:
    """Minimal fallback for basic [section] + key = value TOML on Python < 3.11 without tomli."""
    data: dict[str, Any] = {}
    current = data
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip()
            current = data
            for part in section.split("."):
                current = current.setdefault(part.strip(), {})
            continue
        if "=" not in line:
            continue
        key, raw_val = line.split("=", 1)
        key = key.strip()
        val = raw_val.strip()
        # Strip trailing comment outside quotes
        if val.startswith('"'):
            m = re.match(r'^"((?:[^"\\]|\\.)*)"', val)
            if m:
                current[key] = json.loads(m.group(0))
                continue
        elif val.startswith("'"):
            m = re.match(r"^'([^']*)'", val)
            if m:
                current[key] = m.group(1)
                continue
        val = val.split("#", 1)[0].strip()
        if val in ("true", "false"):
            current[key] = val == "true"
        elif re.fullmatch(r"-?\d+", val):
            current[key] = int(val)
        else:
            current[key] = val
    return data


def load_toml(path: Path) -> dict[str, Any]:
    try:
        if tomllib is not None:
            with path.open("rb") as handle:
                return tomllib.load(handle)
        return _parse_minimal_toml(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, json.JSONDecodeError) as exc:
        raise StateError(f"invalid TOML config {path}: {exc}") from exc


def resolve_config_path(cli_path: Optional[str]) -> Optional[Path]:
    if cli_path:
        path = Path(cli_path).expanduser()
        if not path.is_file():
            raise StateError(f"config file not found: {path}")
        return path
    env_path = os.environ.get(CONFIG_ENV)
    if env_path:
        path = Path(env_path).expanduser()
        if not path.is_file():
            raise StateError(f"${CONFIG_ENV} points to a missing file: {path}")
        return path
    for candidate in (_xdg_config_path(), SKILL_DIR / "config.toml"):
        if candidate.is_file():
            return candidate
    return None


def resolve_library_dir(cli_dir: Optional[str], config: dict[str, Any]) -> Path:
    raw = (
        cli_dir
        or os.environ.get(LIBRARY_ENV)
        or (config.get("library") or {}).get("dir")
    )
    if not raw:
        raise StateError(
            "library directory not specified; pass --library-dir, set "
            f"${LIBRARY_ENV}, or configure [library].dir in config.toml"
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
    warnings: list[str] = []
    if profile not in BUILTIN_PROFILES:
        warnings.append(f"library.json.audience_profile {profile!r} is not a built-in profile ({sorted(BUILTIN_PROFILES)})")
    if profile == "custom" and not (isinstance(data.get("audience_notes"), str) and data["audience_notes"].strip()):
        warnings.append("library.json uses audience_profile='custom' without non-empty audience_notes")
    target_lang = data.get("target_language", "zh")
    nonempty_string(target_lang, "target_language", "library.json")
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


def validate_manifest(
    data: Any, sources_by_id: dict[str, dict[str, Any]]
) -> tuple[dict[str, dict[str, Any]], set[str], list[str]]:
    if not isinstance(data, dict):
        raise StateError("manifest.json must be an object keyed by story id")

    story_keys: set[str] = set()
    warnings: list[str] = []
    for map_key, item in data.items():
        location = f"manifest.json[{map_key!r}]"
        if not isinstance(item, dict):
            raise StateError(f"{location} must be an object")
        item_id = nonempty_string(item.get("id"), "id", location)
        if item_id != map_key:
            raise StateError(f"{location}.id must equal its manifest key")
        source_id = nonempty_string(item.get("source_id"), "source_id", location)
        if source_id not in sources_by_id:
            raise StateError(f"{location} refers to unknown source_id {source_id!r}")
        story_key = nonempty_string(item.get("story_key"), "story_key", location)
        if not story_key.startswith(f"{source_id}::"):
            raise StateError(f"{location}.story_key must start with {source_id!r} followed by '::'")
        if story_key in story_keys:
            raise StateError(f"duplicate manifest story_key: {story_key}")
        status = nonempty_string(item.get("status"), "status", location)
        if status not in ALLOWED_MANIFEST_STATUSES:
            warnings.append(f"{location}.status {status!r} is not a standard status")
        story_keys.add(story_key)
    return data, story_keys, warnings


def validate_queue(
    data: Any,
    sources_by_id: dict[str, dict[str, Any]],
    manifest_ids: set[str],
    manifest_story_keys: set[str],
) -> tuple[dict[str, Any], list[dict[str, Any]], set[str]]:
    if not isinstance(data, dict):
        raise StateError("queue.json must be an object")
    items = data.get("items")
    if not isinstance(items, list):
        raise StateError("queue.json.items must be an array")

    ids: set[str] = set()
    story_keys: set[str] = set()
    for index, item in enumerate(items):
        location = f"queue.json.items[{index}]"
        if not isinstance(item, dict):
            raise StateError(f"{location} must be an object")
        item_id = nonempty_string(item.get("id"), "id", location)
        if item_id in ids:
            raise StateError(f"duplicate queue id: {item_id}")
        if item_id in manifest_ids:
            raise StateError(
                f"queue id collides with existing manifest story id: {item_id}; "
                "use a distinct id or remove the already-processed item from queue"
            )
        ids.add(item_id)

        source_id = nonempty_string(item.get("source_id"), "source_id", location)
        if source_id not in sources_by_id:
            raise StateError(f"{location} refers to unknown source_id {source_id!r}")
        story_key = nonempty_string(item.get("story_key"), "story_key", location)
        if not story_key.startswith(f"{source_id}::"):
            raise StateError(f"{location}.story_key must start with {source_id!r} followed by '::'")
        if story_key in story_keys:
            raise StateError(f"duplicate queue story_key: {story_key}")
        if story_key in manifest_story_keys:
            raise StateError(
                f"already-processed story remains in queue: {story_key}; "
                "move it out of queue instead of collecting it again"
            )
        story_keys.add(story_key)

        nonempty_string(item.get("title"), "title", location)
        status = nonempty_string(item.get("status"), "status", location)
        if status not in ALLOWED_QUEUE_STATUSES:
            raise StateError(f"{location}.status must be one of {sorted(ALLOWED_QUEUE_STATUSES)}")
        priority = item.get("priority", 0)
        if not isinstance(priority, int) or isinstance(priority, bool):
            raise StateError(f"{location}.priority must be an integer")
    return data, items, story_keys


def check_manifest_files(base: Path, manifest: dict[str, dict[str, Any]]) -> list[str]:
    """Verify content paths referenced by manifest entries exist and stay inside base."""
    missing: list[str] = []
    for story_id, item in manifest.items():
        status = str(item.get("status", ""))
        if status.startswith("blocked_"):
            continue
        if status in COMPLETED_MANIFEST_STATUSES:
            for req_field in ("raw_path", "adapted_path"):
                if not item.get(req_field):
                    missing.append(f"{story_id} ({status}) is missing required {req_field}")
        for field in ("raw_path", "translation_path", "adapted_path"):
            rel = item.get(field)
            if not rel:
                continue
            target = (base / str(rel)).resolve()
            try:
                target.relative_to(base)
            except ValueError:
                missing.append(f"{story_id}.{field} escapes library dir: {rel}")
                continue
            if not target.is_file():
                missing.append(f"{story_id}.{field} not found: {rel}")
    return missing


def check_url(url: str, timeout: int) -> tuple[bool, str]:
    headers_attempts = (
        {"User-Agent": USER_AGENT, "Range": "bytes=0-1023"},
        {"User-Agent": USER_AGENT},
    )
    last_detail = ""
    for index, headers in enumerate(headers_attempts):
        request = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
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
    sources: list[dict[str, Any]],
    manifest: dict[str, dict[str, Any]],
    queue_items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    ledger_counts = Counter(str(item["source_id"]) for item in manifest.values())
    queue_counts = Counter(str(item["source_id"]) for item in queue_items)
    stats: list[dict[str, Any]] = []
    for order, source in enumerate(sources):
        source_id = str(source["id"])
        ledger = ledger_counts[source_id]
        queued = queue_counts[source_id]
        stats.append({
            "source_id": source_id,
            "title": source["title"],
            "ledger": ledger,
            "queued": queued,
            "known": ledger + queued,
            "order": order,
        })
    return stats


def calculated_summary(
    sources: list[dict[str, Any]],
    manifest: dict[str, dict[str, Any]],
    queue_items: list[dict[str, Any]],
) -> dict[str, int]:
    status_counts = Counter(str(item.get("status", "unknown")) for item in manifest.values())
    return {
        "verified_sources": len(sources),
        "queued_candidates": sum(1 for item in queue_items if item.get("status") == "candidate"),
        "queue_fetch_failed": sum(1 for item in queue_items if item.get("status") == "fetch_failed"),
        "ledger_stories": len(manifest),
        "ledger_blocked": sum(c for s, c in status_counts.items() if s.startswith("blocked_")),
        "ledger_in_progress": sum(status_counts.get(s, 0) for s in IN_PROGRESS_MANIFEST_STATUSES),
        "ledger_verified": sum(status_counts.get(s, 0) for s in COMPLETED_MANIFEST_STATUSES),
    }


def list_in_progress(manifest: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    items = [
        {
            "id": item["id"],
            "story_key": item["story_key"],
            "title": item.get("title", ""),
            "source_id": item["source_id"],
            "status": item["status"],
        }
        for item in manifest.values()
        if str(item.get("status", "")) in IN_PROGRESS_MANIFEST_STATUSES
    ]
    items.sort(key=lambda item: item["id"])
    return items


def choose_next(
    stats: list[dict[str, Any]], queue_items: list[dict[str, Any]]
) -> tuple[Optional[dict[str, Any]], Optional[dict[str, Any]]]:
    candidates = [item for item in queue_items if item.get("status") == "candidate"]
    candidates.sort(key=lambda item: (-int(item.get("priority", 0)), str(item.get("title", ""))))
    next_candidate = candidates[0] if candidates else None
    next_source = min(stats, key=lambda item: (int(item["known"]), int(item["order"]))) if stats else None
    return next_candidate, next_source


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate a children-stories library (read-only, fail-closed).")
    parser.add_argument("--library-dir", help="path to the story library directory")
    parser.add_argument("--config", help="optional user config.toml path")
    parser.add_argument("--check-files", action="store_true", help="verify raw/translation/adapted paths in manifest exist")
    parser.add_argument("--check-remote", action="store_true", help="check each source catalog/metadata/text endpoint")
    parser.add_argument("--timeout", type=int, default=25)
    args = parser.parse_args()

    try:
        config_path = resolve_config_path(args.config)
        config = load_toml(config_path) if config_path else {}
        base = resolve_library_dir(args.library_dir, config)
        if not base.is_dir():
            raise StateError(f"library directory does not exist: {base}")

        library_meta, meta_warnings = validate_library_meta(base / "library.json")
        sources_path = base / "sources.json"
        manifest_path = base / "manifest.json"
        queue_path = base / "queue.json"

        sources, sources_by_id = validate_sources(load_json(sources_path))
        manifest, manifest_story_keys, manifest_warnings = validate_manifest(load_json(manifest_path), sources_by_id)
        queue, queue_items, queue_story_keys = validate_queue(
            load_json(queue_path), sources_by_id, set(manifest.keys()), manifest_story_keys
        )

        stats = source_statistics(sources, manifest, queue_items)
        summary = calculated_summary(sources, manifest, queue_items)
        in_progress = list_in_progress(manifest)
        next_candidate, next_source = choose_next(stats, queue_items)

        warnings = [*meta_warnings, *manifest_warnings]
        declared_summary = queue.get("summary")
        if declared_summary is not None and declared_summary != summary:
            warnings.append("queue.json.summary is informational and stale; calculated summary was used")

        errors: list[str] = []
        if args.check_files:
            errors.extend(check_manifest_files(base, manifest))

        remote_checks: list[dict[str, Any]] = []
        if args.check_remote:
            for source in sources:
                for field in ("catalog_url", "metadata_url", "text_url"):
                    url = source.get(field)
                    if not url:
                        continue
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
            "target_language": library_meta.get("target_language", "zh"),
            "files": {
                "library": str(base / "library.json"),
                "sources": str(sources_path),
                "manifest": str(manifest_path),
                "queue": str(queue_path),
            },
            "summary": summary,
            "known_story_keys": len(manifest_story_keys | queue_story_keys),
            "in_progress_stories": in_progress,
            "next_candidate": next_candidate,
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
