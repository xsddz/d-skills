#!/usr/bin/env python3
"""Step 1 · Fetch Hacker News stories with full article text and full comment trees.

Writes <run-dir>/hn_data.json. Nothing is truncated at collection time.
"""

from __future__ import annotations

import argparse
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

from common import DATA_FILE, add_common_args, load_config, log, now_local, tz_label, write_json

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None  # type: ignore[assignment]

try:
    import trafilatura
except ImportError:  # pragma: no cover
    trafilatura = None  # type: ignore[assignment]

HN_API_BASE = "https://hacker-news.firebaseio.com/v0"
ALGOLIA_ITEM_URL = "https://hn.algolia.com/api/v1/items/{id}"
HN_ITEM_URL = "https://news.ycombinator.com/item?id={id}"
STORY_LISTS = {"topstories", "beststories", "newstories", "askstories", "showstories"}
COMMENT_SOURCES = {"auto", "algolia", "firebase"}
SCHEMA_VERSION = 2


class HNTextParser(HTMLParser):
    """HN comment HTML → readable text; keeps real href values (HN truncates link labels)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.anchors: list[dict] = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag == "p":
            self.parts.append("\n\n")
        elif tag == "br":
            self.parts.append("\n")
        elif tag == "a":
            self.anchors.append({"href": dict(attrs).get("href") or "", "text": []})

    def _finish_anchor(self):
        if not self.anchors:
            return
        anchor = self.anchors.pop()
        label = "".join(anchor["text"]).strip()
        href = anchor["href"].strip()
        rendered = (href if not label or label == href else f"{label} ({href})") if href else label
        self.parts.append(rendered)

    def handle_endtag(self, tag):
        if tag.lower() == "a":
            self._finish_anchor()

    def handle_data(self, data):
        if self.anchors:
            self.anchors[-1]["text"].append(data)
        else:
            self.parts.append(data)

    def close(self):
        super().close()
        while self.anchors:
            self._finish_anchor()

    def text(self) -> str:
        value = "".join(self.parts)
        value = re.sub(r"[ \t]+", " ", value)
        value = re.sub(r" *\n *", "\n", value)
        value = re.sub(r"\n{3,}", "\n\n", value)
        return value.strip()


def html_to_text(raw: str) -> str:
    if not raw:
        return ""
    parser = HNTextParser()
    try:
        parser.feed(raw)
        parser.close()
        return parser.text()
    except Exception:  # noqa: BLE001 - fall back to a crude strip
        return unescape(re.sub(r"<[^>]+>", "", raw)).strip()


class Fetcher:
    def __init__(self, config: dict):
        self.config = config
        fetch = config["fetch"]
        self.hn_timeout = int(fetch.get("hn_timeout", 10))
        self.algolia_timeout = int(fetch.get("algolia_timeout", 30))
        self.url_timeout = int(fetch.get("url_timeout", 20))
        self.comment_workers = int(fetch.get("comment_concurrency", 10))
        self.comment_source = str(fetch.get("comment_source", "auto")).lower()
        if self.comment_source not in COMMENT_SOURCES:
            raise ValueError(f"fetch.comment_source must be one of {sorted(COMMENT_SOURCES)}, got {self.comment_source!r}")
        self.user_agent = fetch.get("user_agent") or "hn-daily-report"
        self._tls = threading.local()

    def _hn_session(self):
        session = getattr(self._tls, "hn_session", None)
        if session is None:
            session = requests.Session()
            session.headers.update({"User-Agent": self.user_agent})
            self._tls.hn_session = session
        return session

    # ------------------------------------------------------------ HN API
    def item(self, item_id, retries: int = 2):
        url = f"{HN_API_BASE}/item/{item_id}.json"
        last_exc = None
        for attempt in range(retries + 1):
            try:
                response = self._hn_session().get(url, timeout=self.hn_timeout)
                response.raise_for_status()
                return response.json()
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                if attempt < retries:
                    time.sleep(0.5 * (attempt + 1))
        log(f"HN item {item_id} failed: {last_exc}", "fetch")
        return None

    def story_ids(self, list_name: str, top_n: int, retries: int = 2) -> list[int]:
        if list_name not in STORY_LISTS:
            raise ValueError(f"fetch.list must be one of {sorted(STORY_LISTS)}, got {list_name!r}")
        url = f"{HN_API_BASE}/{list_name}.json"
        last_exc = None
        for attempt in range(retries + 1):
            try:
                response = self._hn_session().get(url, timeout=max(15, self.hn_timeout))
                response.raise_for_status()
                return list(response.json())[:top_n]
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                if attempt < retries:
                    time.sleep(0.5 * (attempt + 1))
        raise RuntimeError(f"failed to fetch {list_name}: {last_exc}") from last_exc

    def comments_algolia(self, story_id: int, top_kid_order: list[int], retries: int = 1) -> list[dict]:
        """Fetch the whole comment tree in one Algolia HTTP request.

        Top-level comments are reordered to match Firebase's HN ranking (`top_kid_order`),
        then flattened breadth-first to match the Firebase schema.
        """
        url = ALGOLIA_ITEM_URL.format(id=story_id)
        last_exc = None
        payload = None
        for attempt in range(retries + 1):
            try:
                response = self._hn_session().get(url, timeout=self.algolia_timeout, headers={"Accept": "application/json"})
                response.raise_for_status()
                payload = response.json()
                break
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                if attempt < retries:
                    time.sleep(0.5 * (attempt + 1))
        if not isinstance(payload, dict) or str(payload.get("id")) != str(story_id):
            raise RuntimeError(f"Algolia failed for story {story_id}: {last_exc or 'unexpected payload'}")

        rank_pos = {int(cid): idx for idx, cid in enumerate(top_kid_order)}
        raw_roots = [c for c in (payload.get("children") or []) if isinstance(c, dict)]
        raw_roots.sort(key=lambda c: (rank_pos.get(int(c.get("id") or 0), len(rank_pos)), int(c.get("id") or 0)))

        collected: list[dict] = []
        current_layer: list[tuple[dict, int]] = [(node, 0) for node in raw_roots]
        while current_layer:
            next_layer: list[tuple[dict, int]] = []
            for node, depth in current_layer:
                raw_html = node.get("text") or ""
                children = [c for c in (node.get("children") or []) if isinstance(c, dict)]
                if not raw_html and not children:
                    continue
                author = node.get("author")
                is_deleted = not raw_html and not author
                collected.append({
                    "id": node.get("id"),
                    "parent": node.get("parent_id"),
                    "author": author or ("[deleted]" if is_deleted else "unknown"),
                    "time": node.get("created_at_i"),
                    "text": html_to_text(raw_html),
                    "text_html": raw_html,
                    "kids": [c.get("id") for c in children if c.get("id") is not None],
                    "deleted": is_deleted,
                    "dead": False,
                    "depth": depth,
                })
                next_layer.extend((ch, depth + 1) for ch in children)
            current_layer = next_layer
        return collected

    def comments(self, story_id: int, kids: list[int]) -> tuple[list[dict], str]:
        if not kids:
            return [], "none"
        if self.comment_source == "firebase":
            return self.comments_firebase(kids), "firebase"
        try:
            tree = self.comments_algolia(story_id, kids)
            if tree or self.comment_source == "algolia":
                return tree, "algolia"
            log(f"story {story_id}: Algolia returned 0 comments for {len(kids)} kids, falling back to Firebase", "fetch")
        except Exception as exc:  # noqa: BLE001
            if self.comment_source == "algolia":
                log(f"story {story_id}: {exc}", "fetch")
                return [], "algolia_failed"
            log(f"story {story_id}: {exc}; falling back to Firebase", "fetch")
        return self.comments_firebase(kids), "firebase"

    def comments_firebase(self, ids: list[int], depth: int = 0) -> list[dict]:
        """Breadth-first: every top-level comment first, then each deeper layer, HN order kept."""
        if not ids:
            return []
        fetched: dict[int, dict] = {}
        with ThreadPoolExecutor(max_workers=self.comment_workers) as pool:
            futures = {pool.submit(self.item, cid): cid for cid in ids}
            for future in as_completed(futures):
                data = future.result()
                if data:
                    fetched[futures[future]] = data
        layer: list[dict] = []
        next_ids: list[int] = []
        for cid in ids:
            data = fetched.get(cid)
            if not data:
                continue
            raw = data.get("text", "") or ""
            kids = data.get("kids", []) or []
            layer.append({
                "id": data.get("id", cid),
                "parent": data.get("parent"),
                "author": data.get("by", "[deleted]" if data.get("deleted") else "unknown"),
                "time": data.get("time"),
                "text": html_to_text(raw),
                "text_html": raw,
                "kids": kids,
                "deleted": bool(data.get("deleted", False)),
                "dead": bool(data.get("dead", False)),
                "depth": depth,
            })
            next_ids.extend(kids)
        return layer + self.comments_firebase(next_ids, depth + 1)

    # ------------------------------------------------------------ article body
    def should_skip(self, url: str) -> bool:
        if not url:
            return True
        try:
            parsed = urlparse(url)
        except ValueError:
            return True
        host = (parsed.netloc or "").lower()
        path = (parsed.path or "").lower()
        content = self.config["content"]
        if any(host == d or host.endswith("." + d) for d in content.get("skip_url_domains", [])):
            return True
        return any(path.endswith(ext) for ext in content.get("skip_url_extensions", []))

    def article_body(self, url: str) -> str:
        if trafilatura is None:
            return ""
        try:
            # Stateless request so third-party cookies never leak across threads or domains.
            response = requests.get(
                url, timeout=self.url_timeout, allow_redirects=True, headers={"User-Agent": self.user_agent}
            )
            if response.status_code != 200:
                return ""
            body = trafilatura.extract(
                response.content,
                include_comments=False,
                include_tables=False,
                no_fallback=False,
                favor_precision=True,
            )
            return (body or "").strip()
        except Exception as exc:  # noqa: BLE001
            log(f"body fetch failed {url[:70]}: {type(exc).__name__}", "fetch")
            return ""

    # ------------------------------------------------------------ one story
    def story(self, rank: int, story_id: int):
        story = self.item(story_id)
        if not story:
            return None
        hn_url = HN_ITEM_URL.format(id=story_id)
        external_url = story.get("url") or ""
        comments, comments_source = self.comments(story_id, story.get("kids", []) or [])

        self_text = html_to_text(story.get("text", "") or "")
        if not external_url and self_text:
            body, status = self_text, "self_post"
        elif self.should_skip(external_url):
            body, status = "", "skipped"
        else:
            body = self.article_body(external_url)
            status = "ok" if body else "failed"

        return {
            "rank": rank,
            "id": story.get("id", story_id),
            "type": story.get("type", "story"),
            "title": story.get("title", ""),
            "url": external_url or hn_url,
            "hn_url": hn_url,
            "score": story.get("score", 0),
            "by": story.get("by", "unknown"),
            "time": story.get("time"),
            "descendants": story.get("descendants", 0),
            "story_text": self_text,
            "article_body": body,
            "body_status": status,
            "comments_source": comments_source,
            "comments": comments,
        }


def run(run_dir: Path, config: dict) -> dict:
    if requests is None:
        raise RuntimeError("missing dependency 'requests': pip install requests")
    if trafilatura is None:
        log("⚠️  trafilatura not installed, article bodies will be skipped (pip install trafilatura)", "fetch")

    fetch_cfg = config["fetch"]
    list_name = fetch_cfg.get("list", "topstories")
    top_n = int(fetch_cfg.get("top_n", 30))
    fetcher = Fetcher(config)
    fetched_at = now_local(config)

    ids = fetcher.story_ids(list_name, top_n)
    log(f"{list_name}: {len(ids)} story ids, fetching with concurrency {fetch_cfg.get('story_concurrency', 8)}", "fetch")

    by_id: dict[int, dict] = {}
    with ThreadPoolExecutor(max_workers=int(fetch_cfg.get("story_concurrency", 8))) as pool:
        futures = {pool.submit(fetcher.story, rank, sid): sid for rank, sid in enumerate(ids, 1)}
        done = 0
        for future in as_completed(futures):
            sid = futures[future]
            try:
                article = future.result()
            except Exception as exc:  # noqa: BLE001
                log(f"story {sid} failed: {exc}", "fetch")
                continue
            if article:
                by_id[sid] = article
                done += 1
                if done % 5 == 0 or done == len(ids):
                    log(f"progress {done}/{len(ids)}", "fetch")

    articles = [by_id[sid] for sid in ids if sid in by_id]
    for rank, article in enumerate(articles, 1):
        article["rank"] = rank
    if not articles:
        raise RuntimeError("no stories fetched")

    stats = {
        "total": len(articles),
        "body_ok": sum(a["body_status"] == "ok" for a in articles),
        "body_self_post": sum(a["body_status"] == "self_post" for a in articles),
        "body_skipped": sum(a["body_status"] == "skipped" for a in articles),
        "body_failed": sum(a["body_status"] == "failed" for a in articles),
        "comments_fetched": sum(len(a["comments"]) for a in articles),
        "comments_reported": sum(int(a.get("descendants") or 0) for a in articles),
        "comments_via_algolia": sum(a.get("comments_source") == "algolia" for a in articles),
        "comments_via_firebase": sum(a.get("comments_source") == "firebase" for a in articles),
    }
    data = {
        "schema_version": SCHEMA_VERSION,
        "source": {"site": "news.ycombinator.com", "api": HN_API_BASE, "list": list_name, "top_n": top_n},
        "fetch_time": fetched_at.isoformat(timespec="seconds"),
        "fetch_time_display": f"{fetched_at.strftime('%Y-%m-%d %H:%M:%S')} {tz_label(config)}",
        "timezone": config["report"].get("timezone", ""),
        "fetch_stats": stats,
        "articles": articles,
    }
    out = run_dir / DATA_FILE
    write_json(out, data)
    log(f"✅ {out.name}: {stats}", "fetch")
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_common_args(parser)
    args = parser.parse_args()
    config, _ = load_config(args.config)
    run_dir = Path(args.run_dir).expanduser().resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    run(run_dir, config)
    return 0


if __name__ == "__main__":
    sys.exit(main())
