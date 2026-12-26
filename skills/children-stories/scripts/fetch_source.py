#!/usr/bin/env python3
"""Fetch, cache, inspect, and extract a single story from a public-domain source.

Pure Python standard library. Designed for reading large public-domain books
(Project Gutenberg plain text, Wikisource HTML, etc.) without loading an entire
book into context or copying text by hand:

  head    Show the header / table of contents with line numbers (verify edition & license)
  search  Find candidate story titles or headings with line numbers
  read    Read a specific line range to verify completeness and suitability
  extract Save the exact verbatim line range to a Markdown file with frontmatter

This script never bulk-splits a book and never modifies library.json,
sources.json, or stories.json.

Exit codes: 0 ok, 1 invalid arguments, missing source, network failure, or refused overwrite.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import ipaddress
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Optional

USER_AGENT = "children-stories-fetcher/1.0 (+public-domain-reader)"
SKILL_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = SKILL_DIR / "config.json"
DEFAULT_MAX_READ_LINES = 1000


class FetchError(RuntimeError):
    """Raised when source resolution, download, or extraction fails."""


# ---------------------------------------------------------------- html -> text

class _SimpleHTMLText(HTMLParser):
    """Strip scripts/styles and turn HTML into clean line-oriented plain text."""

    BLOCK_TAGS = {
        "p", "div", "section", "article", "h1", "h2", "h3", "h4", "h5", "h6",
        "li", "blockquote", "pre", "tr", "hr",
    }
    SKIP_TAGS = {"script", "style", "noscript", "nav", "header", "footer"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        tag = tag.lower()
        if tag in self.SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag == "br":
            self._parts.append("\n")
        elif tag in self.BLOCK_TAGS:
            self._parts.append("\n\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in self.SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        if tag in self.BLOCK_TAGS:
            self._parts.append("\n\n")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self._parts.append(data)

    def text(self) -> str:
        raw = "".join(self._parts)
        raw = raw.replace("\r\n", "\n").replace("\r", "\n")
        lines = [re.sub(r"[ \t]+", " ", line).strip() for line in raw.split("\n")]
        cleaned = "\n".join(lines)
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
        return cleaned.strip() + "\n"


def html_to_text(raw_html: str) -> str:
    parser = _SimpleHTMLText()
    parser.feed(raw_html)
    parser.close()
    return parser.text()


def _looks_like_html(content_type: str, sample: str) -> bool:
    ct = (content_type or "").lower()
    if "html" in ct:
        return True
    head = sample.lstrip()[:200].lower()
    return head.startswith("<!doctype html") or head.startswith("<html")


# ---------------------------------------------------------------- config & source

def load_config(cli_path: Optional[str]) -> dict[str, Any]:
    if cli_path:
        path = Path(cli_path).expanduser()
        if not path.is_file():
            raise FetchError(f"config file not found: {path}")
    elif CONFIG_PATH.is_file():
        path = CONFIG_PATH
    else:
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FetchError(f"invalid config file {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise FetchError(f"config file {path} must contain a JSON object")
    return data


def resolve_library_dir(cli_dir: Optional[str], config: dict[str, Any]) -> Path:
    raw = cli_dir or config.get("library_dir")
    if not raw:
        raise FetchError(
            "library directory not specified; pass --library-dir, configure config.json, or use --url for ad-hoc mode"
        )
    base = Path(str(raw)).expanduser().resolve()
    if not base.is_dir():
        raise FetchError(f"library directory does not exist: {base}")
    return base


def load_source_entry(library_dir: Path, source_id: str) -> dict[str, Any]:
    sources_path = library_dir / "sources.json"
    if not sources_path.is_file():
        raise FetchError(f"missing sources.json in {library_dir}")
    try:
        payload = json.loads(sources_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FetchError(f"invalid sources.json: {exc}") from exc
    sources = payload.get("sources") if isinstance(payload, dict) else None
    if not isinstance(sources, list):
        raise FetchError("sources.json.sources must be an array")
    for entry in sources:
        if isinstance(entry, dict) and entry.get("id") == source_id:
            if entry.get("status") != "verified_source":
                raise FetchError(f"source {source_id!r} is not marked verified_source")
            if not entry.get("text_url"):
                raise FetchError(f"source {source_id!r} has no text_url")
            return entry
    raise FetchError(f"source id {source_id!r} not found in {sources_path}")


# ---------------------------------------------------------------- download & cache

def _validate_http_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise FetchError(f"only http(s) URLs are supported, got {url!r}")
    return url


def _decode_bytes(raw: bytes, charset_hint: Optional[str]) -> str:
    hint = "utf-8-sig" if (charset_hint or "").lower() in ("utf-8", "utf8") else charset_hint
    candidates = [c for c in (hint, "utf-8-sig", "utf-8", "cp1252", "latin-1") if c]
    for enc in candidates:
        try:
            return raw.decode(enc).lstrip("\ufeff")
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("utf-8", errors="replace").lstrip("\ufeff")


def _is_loopback(url: str) -> bool:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if host in ("localhost", "127.0.0.1", "::1"):
        return True
    try:
        return bool(host) and ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def download_text(url: str, timeout: int) -> str:
    _validate_http_url(url)
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept-Encoding": "gzip",
        },
    )
    opener = (
        urllib.request.build_opener(urllib.request.ProxyHandler({}))
        if _is_loopback(url)
        else urllib.request.build_opener()
    )
    try:
        with opener.open(request, timeout=timeout) as response:
            status = getattr(response, "status", 200)
            if not 200 <= status < 400:
                raise FetchError(f"HTTP {status} fetching {url}")
            raw = response.read()
            if (response.headers.get("Content-Encoding") or "").lower() == "gzip":
                raw = gzip.decompress(raw)
            content_type = response.headers.get("Content-Type") or ""
            charset = response.headers.get_content_charset()
    except urllib.error.HTTPError as exc:
        raise FetchError(f"HTTP {exc.code} fetching {url}: {exc.reason}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise FetchError(f"failed to fetch {url}: {exc}") from exc

    text = _decode_bytes(raw, charset)
    if _looks_like_html(content_type, text):
        text = html_to_text(text)
    else:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text


def resolve_cached_text(args: argparse.Namespace) -> tuple[list[str], Optional[dict[str, Any]], Path]:
    """Return (lines, source_entry_or_None, cache_path)."""
    if bool(args.source) == bool(args.url):
        raise FetchError("specify exactly one of --source or --url")

    source_entry: Optional[dict[str, Any]] = None
    if args.source:
        config = load_config(args.config)
        library_dir = resolve_library_dir(args.library_dir, config)
        source_entry = load_source_entry(library_dir, args.source)
        url = str(source_entry["text_url"])
        safe_id = re.sub(r"[^A-Za-z0-9._-]+", "_", args.source)
        cache_dir = library_dir / ".cache"
        cache_path = cache_dir / f"{safe_id}.txt"
    else:
        url = _validate_http_url(str(args.url))
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]
        cache_dir = Path(tempfile.gettempdir()) / "children-stories-cache"
        cache_path = cache_dir / f"url-{digest}.txt"

    if args.refresh or not cache_path.is_file():
        text = download_text(url, args.timeout)
        cache_dir.mkdir(parents=True, exist_ok=True)
        tmp = cache_path.with_suffix(".txt.tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, cache_path)
    else:
        text = cache_path.read_text(encoding="utf-8")

    return text.splitlines(), source_entry, cache_path


# ---------------------------------------------------------------- subcommands

def _slice_lines(lines: list[str], start: int, end: int) -> list[tuple[int, str]]:
    total = len(lines)
    if total == 0:
        raise FetchError("source text is empty")
    if start < 1 or end < start:
        raise FetchError(f"invalid line range: {start}..{end} (1-indexed, start <= end)")
    if start > total:
        raise FetchError(f"--start {start} exceeds source line count ({total})")
    clamped_end = min(end, total)
    return [(idx, lines[idx - 1]) for idx in range(start, clamped_end + 1)]


def cmd_head(args: argparse.Namespace) -> int:
    lines, _, cache_path = resolve_cached_text(args)
    count = max(1, int(args.lines))
    shown = lines[:count]
    print(f"# cache: {cache_path} · total_lines: {len(lines)} · showing 1..{len(shown)}", file=sys.stderr)
    for idx, line in enumerate(shown, 1):
        print(f"{idx:6d} | {line}")
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    lines, _, cache_path = resolve_cached_text(args)
    flags = 0 if args.case_sensitive else re.IGNORECASE
    try:
        pattern = re.compile(args.query if args.regex else re.escape(args.query), flags)
    except re.error as exc:
        raise FetchError(f"invalid regex {args.query!r}: {exc}") from exc

    matches = [idx for idx, line in enumerate(lines, 1) if pattern.search(line)]
    total_matches = len(matches)
    shown_matches = matches[: max(1, int(args.limit))]
    print(
        f"# cache: {cache_path} · total_lines: {len(lines)} · matches: {total_matches} (showing {len(shown_matches)})",
        file=sys.stderr,
    )
    ctx = max(0, int(args.context))
    last_printed = 0
    for match_line in shown_matches:
        lo = max(1, match_line - ctx)
        hi = min(len(lines), match_line + ctx)
        if last_printed and lo > last_printed + 1:
            print("---")
        for idx in range(max(lo, last_printed + 1), hi + 1):
            marker = ">" if idx == match_line else " "
            print(f"{idx:6d}{marker}| {lines[idx - 1]}")
            last_printed = idx
    return 0


def cmd_read(args: argparse.Namespace) -> int:
    lines, _, cache_path = resolve_cached_text(args)
    selected = _slice_lines(lines, args.start, args.end)
    if len(selected) > DEFAULT_MAX_READ_LINES and not args.allow_large:
        raise FetchError(
            f"requested {len(selected)} lines (limit {DEFAULT_MAX_READ_LINES}); "
            "narrow --start/--end or pass --allow-large"
        )
    print(
        f"# cache: {cache_path} · total_lines: {len(lines)} · lines {selected[0][0]}..{selected[-1][0]}",
        file=sys.stderr,
    )
    for idx, line in selected:
        if args.numbers:
            print(f"{idx:6d} | {line}")
        else:
            print(line)
    return 0


def _yaml_scalar(value: str) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def _build_frontmatter(args: argparse.Namespace, source: Optional[dict[str, Any]]) -> str:
    fields: list[tuple[str, str]] = []
    title = args.title or ""
    if title:
        fields.append(("title", title))
    if source:
        if source.get("author"):
            fields.append(("author", str(source["author"])))
        if source.get("translator"):
            fields.append(("translator", str(source["translator"])))
        if source.get("source_name"):
            fields.append(("source_name", str(source["source_name"])))
        if source.get("catalog_url"):
            fields.append(("source_url", str(source["catalog_url"])))
        if args.locator:
            fields.append(("source_locator", str(args.locator)))
        if source.get("license"):
            fields.append(("license", str(source["license"])))
        if source.get("language"):
            fields.append(("language", str(source["language"])))
    else:
        if args.url:
            fields.append(("source_url", str(args.url)))
        if args.locator:
            fields.append(("source_locator", str(args.locator)))
    if args.story_key:
        fields.append(("story_key", str(args.story_key)))
    lines = ["---", *(f"{k}: {_yaml_scalar(v)}" for k, v in fields), "---", ""]
    return "\n".join(lines)


def cmd_extract(args: argparse.Namespace) -> int:
    lines, source, _ = resolve_cached_text(args)
    selected = _slice_lines(lines, args.start, args.end)
    body = "\n".join(line for _, line in selected).strip()
    if not body:
        raise FetchError(f"selected line range {args.start}..{args.end} is blank")

    out = Path(args.output).expanduser().resolve()
    if out.exists() and not args.overwrite:
        raise FetchError(f"refusing to overwrite existing file {out}; pass --overwrite to replace it")

    content = body + "\n" if args.plain else _build_frontmatter(args, source) + "\n" + body + "\n"
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, out)

    print(
        json.dumps(
            {
                "status": "extracted",
                "output": str(out),
                "lines": [selected[0][0], selected[-1][0]],
                "chars": len(body),
            },
            ensure_ascii=False,
        )
    )
    return 0


def _add_source_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--source", help="source id from <library_dir>/sources.json")
    parser.add_argument("--url", help="direct public-domain http(s) URL (for ad-hoc mode without a library)")
    parser.add_argument("--library-dir", help="path to the story library directory")
    parser.add_argument("--config", help="config.json path (default: <skill>/config.json)")
    parser.add_argument("--refresh", action="store_true", help="re-download source instead of using cached copy")
    parser.add_argument("--timeout", type=int, default=30, help="HTTP timeout in seconds (default: 30)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Fetch, cache, inspect, and extract a single story from a verified public-domain source.",
        epilog="Exit codes: 0 ok, 1 error (invalid args, missing source, network failure, or refused overwrite).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_head = sub.add_parser("head", help="show leading lines with line numbers (verify edition, license, TOC)")
    _add_source_args(p_head)
    p_head.add_argument("--lines", type=int, default=120, help="number of leading lines to print (default: 120)")
    p_head.set_defaults(func=cmd_head)

    p_search = sub.add_parser("search", help="search cached source text and print matching line numbers")
    _add_source_args(p_search)
    p_search.add_argument("--query", required=True, help="substring (or regex with --regex) to search")
    p_search.add_argument("--regex", action="store_true", help="treat --query as a regular expression")
    p_search.add_argument("--case-sensitive", action="store_true", help="case-sensitive search")
    p_search.add_argument("--context", type=int, default=0, help="context lines before and after each match")
    p_search.add_argument("--limit", type=int, default=50, help="max matches to print (default: 50)")
    p_search.set_defaults(func=cmd_search)

    p_read = sub.add_parser("read", help="read a specific 1-indexed inclusive line range")
    _add_source_args(p_read)
    p_read.add_argument("--start", type=int, required=True, help="start line (1-indexed, inclusive)")
    p_read.add_argument("--end", type=int, required=True, help="end line (1-indexed, inclusive)")
    p_read.add_argument("--numbers", action="store_true", help="prefix each line with its line number")
    p_read.add_argument("--allow-large", action="store_true", help=f"allow reading more than {DEFAULT_MAX_READ_LINES} lines")
    p_read.set_defaults(func=cmd_read)

    p_extract = sub.add_parser("extract", help="save an exact line range to a file with optional YAML frontmatter")
    _add_source_args(p_extract)
    p_extract.add_argument("--start", type=int, required=True, help="start line (1-indexed, inclusive)")
    p_extract.add_argument("--end", type=int, required=True, help="end line (1-indexed, inclusive)")
    p_extract.add_argument("--output", required=True, help="destination Markdown path (e.g. <library>/raw/<slug>.en.md)")
    p_extract.add_argument("--title", help="story title for frontmatter")
    p_extract.add_argument("--locator", help="story title / chapter locator within the source")
    p_extract.add_argument("--story-key", help="immutable story key (<source_id>::<normalized-title>)")
    p_extract.add_argument("--plain", action="store_true", help="write verbatim text without YAML frontmatter")
    p_extract.add_argument("--overwrite", action="store_true", help="allow overwriting an existing output file")
    p_extract.set_defaults(func=cmd_extract)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return args.func(args)
    except FetchError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
