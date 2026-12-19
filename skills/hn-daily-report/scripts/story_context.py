#!/usr/bin/env python3
"""Deep dive · Pull one story's full material out of a report run.

Selects a story from <run>/hn_data.json by --rank, --id or --title and prints it
as readable Markdown (default) or JSON: snapshot metadata, Chinese summary, full
article body, and the whole comment tree in thread order.

--refresh-comments additionally fetches the *current* comment tree from the
Algolia HN API; the snapshot and the refresh are labelled with their own times.
--refetch-body re-extracts the article body if the snapshot has none.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from common import (
    DATA_FILE, SUMMARIES_FILE, load_config, log, read_json, resolve_output_root, resolve_run_dir,
)

ALGOLIA_ITEM_URL = "https://hn.algolia.com/api/v1/items/{id}"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def fmt_epoch(value) -> str:
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return str(value or "")


def select_story(data: dict, rank: Optional[int], story_id: Optional[int], title: Optional[str]) -> dict:
    articles = data.get("articles", [])
    if rank is not None:
        for index, article in enumerate(articles, 1):
            if (article.get("rank") or index) == rank:
                return article
        raise SystemExit(f"rank {rank} not in this run (1-{len(articles)})")
    if story_id is not None:
        for article in articles:
            if int(article.get("id", 0)) == story_id:
                return article
        raise SystemExit(f"story id {story_id} not in this run; use --refresh-comments with --id only for stories in the run")
    query = (title or "").strip().lower()
    matches = [a for a in articles if query in str(a.get("title", "")).lower()]
    if len(matches) == 1:
        return matches[0]
    listing = "\n".join(f"  #{a.get('rank')} {a.get('id')}: {a.get('title')}" for a in (matches or articles))
    raise SystemExit(("ambiguous title, candidates:\n" if matches else f"no title contains {title!r}; stories:\n") + listing)


# ---------------------------------------------------------------- comment trees

def snapshot_tree(article: dict) -> list[dict]:
    """Rebuild nested threads from the flat breadth-first snapshot list."""
    comments = article.get("comments") or []
    by_id = {c["id"]: dict(c, children=[]) for c in comments}
    roots: list[dict] = []
    for c in comments:
        node = by_id[c["id"]]
        parent = by_id.get(c.get("parent"))
        (parent["children"] if parent else roots).append(node)
    order = {c["id"]: i for i, c in enumerate(comments)}

    def sort(nodes: list[dict], kid_order: Optional[list] = None) -> list[dict]:
        if kid_order:
            pos = {k: i for i, k in enumerate(kid_order)}
            nodes.sort(key=lambda n: pos.get(n["id"], len(pos) + order.get(n["id"], 0)))
        for n in nodes:
            sort(n["children"], n.get("kids"))
        return nodes

    return sort(roots)


def fetch_algolia_tree(story_id: int, timeout: int = 30) -> tuple[list[dict], dict]:
    import requests

    response = requests.get(ALGOLIA_ITEM_URL.format(id=story_id), timeout=timeout,
                            headers={"Accept": "application/json"})
    response.raise_for_status()
    payload = response.json()
    if str(payload.get("id")) != str(story_id):
        raise RuntimeError(f"Algolia returned unexpected id {payload.get('id')!r}")
    from fetch import html_to_text

    def convert(node: dict, depth: int) -> Optional[dict]:
        text = html_to_text(node.get("text") or "")
        children = [c for c in (convert(ch, depth + 1) for ch in node.get("children") or [] if isinstance(ch, dict)) if c]
        if not text and not children:
            return None
        return {"id": node.get("id"), "author": node.get("author") or "[deleted]", "time": node.get("created_at"),
                "text": text or "[deleted]", "depth": depth, "children": children}

    roots = [c for c in (convert(ch, 0) for ch in payload.get("children") or [] if isinstance(ch, dict)) if c]
    meta = {"source": "hn.algolia.com (current visible tree)", "retrieved_at": utc_now(),
            "points": payload.get("points"), "note": "deleted / unindexed comments are not included"}
    return roots, meta


def count_tree(nodes: list[dict]) -> int:
    return sum(1 + count_tree(n.get("children", [])) for n in nodes)


def tree_markdown(nodes: list[dict], lines: list[str], depth: int = 0) -> None:
    for node in nodes:
        if node.get("deleted") or node.get("dead"):
            label = "[deleted]" if node.get("deleted") else "[dead]"
            if not node.get("children"):
                continue
            text = label
        else:
            text = node.get("text") or ""
        indent = "  " * depth
        lines.append(f"{indent}- **{node.get('author')}** · {fmt_epoch(node.get('time'))} · #{node.get('id')}")
        for para in text.splitlines() or [""]:
            lines.append(f"{indent}  {para}" if para.strip() else f"{indent}  ")
        tree_markdown(node.get("children", []), lines, depth + 1)


# ---------------------------------------------------------------- output

def build(args: argparse.Namespace) -> dict:
    config, _ = load_config(args.config)
    if args.data:
        data_path = Path(args.data).expanduser().resolve()
        run_dir = data_path.parent
    else:
        run_dir = resolve_run_dir(args.run, resolve_output_root(config, args.output_root))
        data_path = run_dir / DATA_FILE
    data = read_json(data_path)
    article = select_story(data, args.rank, args.id, args.title)

    summary = None
    if (run_dir / SUMMARIES_FILE).exists():
        summary = next((s for s in read_json(run_dir / SUMMARIES_FILE) if s.get("id") == article["id"]), None)

    body, body_source = article.get("article_body") or "", f"snapshot ({article.get('body_status')})"
    if not body and args.refetch_body and article.get("url") and article.get("url") != article.get("hn_url"):
        from fetch import Fetcher
        body = Fetcher(config).article_body(article["url"])
        body_source = f"refetched at {utc_now()}" if body else "refetch failed"

    result = {
        "run_dir": str(run_dir),
        "snapshot_time": data.get("fetch_time_display") or data.get("fetch_time"),
        "story": {k: article.get(k) for k in ("rank", "id", "title", "url", "hn_url", "score", "by", "time", "descendants", "type")},
        "summary": summary,
        "article": {"body_source": body_source, "body": body},
        "comments": {"source": f"snapshot {data.get('fetch_time_display') or data.get('fetch_time')}",
                     "count": len(article.get("comments") or []), "tree": snapshot_tree(article)},
    }
    if args.refresh_comments:
        try:
            tree, meta = fetch_algolia_tree(int(article["id"]))
            result["comments_refreshed"] = dict(meta, count=count_tree(tree), tree=tree)
        except Exception as exc:  # noqa: BLE001
            log(f"⚠️  Algolia refresh failed: {exc}", "story")
            result["comments_refreshed"] = {"error": str(exc), "retrieved_at": utc_now()}
    return result


def to_markdown(ctx: dict) -> str:
    story = ctx["story"]
    lines = [f"# {story.get('title')}", ""]
    if ctx.get("summary"):
        lines += [f"**{ctx['summary'].get('title_zh')}**", ""]
    lines += [
        f"- 日报快照：{ctx['snapshot_time']} · 第 {story.get('rank')} 名",
        f"- 快照数据：{story.get('score')} 分 · {story.get('descendants')} 条评论 · 作者 {story.get('by')} · 发帖 {fmt_epoch(story.get('time'))}",
        f"- 原文：{story.get('url')}",
        f"- 讨论：{story.get('hn_url')}",
        "",
    ]
    if ctx.get("summary") and not ctx["summary"].get("failed"):
        lines += ["## 日报摘要", "", ctx["summary"].get("summary", ""), ""]
        for c in ctx["summary"].get("comments_summary") or []:
            lines.append(f"- {c}")
        lines.append("")
    lines += [f"## 原文正文（{ctx['article']['body_source']}）", "", ctx["article"]["body"] or "（无正文）", ""]
    comments = ctx["comments"]
    lines += [f"## 评论树（{comments['source']}，{comments['count']} 条）", ""]
    tree_markdown(comments["tree"], lines)
    refreshed = ctx.get("comments_refreshed")
    if refreshed:
        lines += ["", f"## 当前评论树（{refreshed.get('source', 'Algolia')}，获取于 {refreshed.get('retrieved_at')}）", ""]
        if refreshed.get("error"):
            lines.append(f"刷新失败：{refreshed['error']}")
        else:
            lines.append(f"当前分数 {refreshed.get('points')} · {refreshed.get('count')} 条可见评论（{refreshed.get('note')}）")
            lines.append("")
            tree_markdown(refreshed["tree"], lines)
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config")
    parser.add_argument("--output-root", help="parent directory of runs (default from config)")
    parser.add_argument("--run", default="latest", help="'latest' (default), a run name, or a run path")
    parser.add_argument("--data", help="path to an hn_data.json (overrides --run)")
    pick = parser.add_mutually_exclusive_group(required=True)
    pick.add_argument("--rank", type=int, help="rank in the report (No.NN)")
    pick.add_argument("--id", type=int, help="HN story id")
    pick.add_argument("--title", help="unique substring of the English title")
    parser.add_argument("--refresh-comments", action="store_true", help="also fetch the current tree from Algolia")
    parser.add_argument("--refetch-body", action="store_true", help="re-extract the article body if the snapshot has none")
    parser.add_argument("--format", choices=("md", "json"), default="md")
    parser.add_argument("-o", "--output", help="write to this file instead of stdout")
    args = parser.parse_args()

    ctx = build(args)
    text = to_markdown(ctx) if args.format == "md" else json.dumps(ctx, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        out = Path(args.output).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(out)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
