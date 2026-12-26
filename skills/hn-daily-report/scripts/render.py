#!/usr/bin/env python3
"""Step 4 · Render the newspaper-style HTML report (and a Markdown overview).

Reads hn_data.json + summaries.json (+ topics.json), writes report.html and report.md.

Tiers: rank 1 → headline, rank 2-5 → lead, rank 6+ → standard.
"""

from __future__ import annotations

import argparse
import html
import json
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from common import (
    DATA_FILE, HTML_FILE, MARKDOWN_FILE, SUMMARIES_FILE, TOPICS_FILE,
    add_common_args, load_config, log, parse_fetch_time, read_json, template_path, tz_label,
)

try:
    import cnlunar
except ImportError:  # optional dependency
    cnlunar = None  # type: ignore[assignment]

WEEKDAY_ZH = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]


def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def lunar_string(day: date) -> str:
    """'丙午年（马）四月初十', plus ' · 小满' only when the day itself is a solar term."""
    if cnlunar is None:
        return ""
    try:
        lunar = cnlunar.Lunar(datetime(day.year, day.month, day.day))
        month = lunar.lunarMonthCn
        if month.endswith(("大", "小")):
            month = month[:-1]
        text = f"{lunar.year8Char}年（{lunar.chineseYearZodiac}）{month}{lunar.lunarDayCn}"
        term = lunar.todaySolarTerms
        return f"{text} · {term}" if term and term != "无" else text
    except Exception:  # noqa: BLE001
        return ""


def tier_for(rank: int) -> str:
    if rank == 1:
        return "headline"
    return "lead" if rank <= 5 else "standard"


def validate_summaries(summaries, articles: list[dict]) -> dict:
    """Check summaries.json against hn_data.json; raise one error listing every problem."""
    if not isinstance(summaries, list):
        raise ValueError("summaries.json must be a JSON array of objects")
    problems: list[str] = []
    by_id: dict = {}
    for index, item in enumerate(summaries):
        if not isinstance(item, dict):
            problems.append(f"item {index} is not an object")
            continue
        try:
            sid = int(item.get("id"))
        except (TypeError, ValueError):
            problems.append(f"item {index} has no integer id")
            continue
        if sid in by_id:
            problems.append(f"duplicate summary for id {sid}")
            continue
        for field in ("title_zh", "summary"):
            if not isinstance(item.get(field), str) or not item[field].strip():
                problems.append(f"id {sid}: {field} must be a non-empty string")
        raw_comments = item.get("comments_summary", [])
        if not isinstance(raw_comments, list):
            problems.append(f"id {sid}: comments_summary must be a list")
            cleaned_comments: list[str] = []
        else:
            cleaned_comments = []
            for entry in raw_comments:
                if not isinstance(entry, str):
                    problems.append(f"id {sid}: comments_summary entries must be strings")
                    break
                if entry.strip():
                    cleaned_comments.append(entry.strip())
        by_id[sid] = dict(item, id=sid, comments_summary=cleaned_comments)
    missing = [a["id"] for a in articles if int(a["id"]) not in by_id]
    if missing:
        problems.append(f"no summary for story ids {missing}")
    if problems:
        raise ValueError("summaries.json is incomplete or invalid: " + "; ".join(problems))
    return by_id


class ReportContext:
    """Everything both renderers need, computed once."""

    def __init__(self, run_dir: Path, config: dict):
        self.config = config
        self.data = read_json(run_dir / DATA_FILE)
        summaries_path = run_dir / SUMMARIES_FILE
        if not summaries_path.exists():
            raise FileNotFoundError(
                f"{summaries_path} not found; write it (agent summarizer) or run the summarize step first"
            )
        self.summary_by_id = validate_summaries(read_json(summaries_path), self.data.get("articles", []))
        self.topics: list[str] = []
        topics_path = run_dir / TOPICS_FILE
        if topics_path.exists():
            try:
                self.topics = list(read_json(topics_path).get("topics") or [])[:5]
            except Exception as exc:  # noqa: BLE001
                log(f"⚠️  cannot read {TOPICS_FILE}: {exc}", "render")

        self.items: list[tuple[int, dict, dict]] = []
        for index, article in enumerate(self.data.get("articles", []), 1):
            summary = self.summary_by_id.get(int(article["id"]))
            if not summary:
                log(f"⚠️  story {article['id']} has no summary, skipped", "render")
                continue
            self.items.append((article.get("rank") or index, article, summary))

        fetched: Optional[datetime] = parse_fetch_time(self.data)
        report = config["report"]
        self.title = report.get("title") or "The Hacker Daily"
        self.footer = report.get("footer") or "news.ycombinator.com"
        self.report_date = fetched.strftime("%Y-%m-%d") if fetched else ""
        self.masthead_date = (
            f"{fetched.strftime('%Y年%m月%d日')} · {WEEKDAY_ZH[fetched.weekday()]}" if fetched else ""
        )
        self.edition = f"第 {fetched.strftime('%H%M%S')} 期" if fetched else ""
        self.fetch_display = self.data.get("fetch_time_display") or (
            f"{fetched.strftime('%Y-%m-%d %H:%M:%S')} {tz_label(config)}" if fetched else ""
        )
        self.lunar = lunar_string(fetched.date()) if (fetched and report.get("show_lunar", True)) else ""
        self.total_comments = sum(int(a.get("descendants") or 0) for a in self.data.get("articles", []))


# ---------------------------------------------------------------- HTML

def card_html(rank: int, article: dict, summary: dict) -> str:
    comments = summary.get("comments_summary") or []
    comments_block = ""
    if comments:
        items = "\n".join(f"                    <li>{esc(c)}</li>" for c in comments)
        comments_block = (
            '            <div class="comments">\n'
            "                <h3>评论精华</h3>\n"
            "                <ul>\n"
            f"{items}\n"
            "                </ul>\n"
            "            </div>\n"
        )
    hn_url = article.get("hn_url") or f"https://news.ycombinator.com/item?id={article['id']}"
    url = article.get("url") or hn_url
    link_btns = []
    if url != hn_url:
        link_btns.append(f'                <a href="{esc(url)}" class="link-btn" target="_blank">🔗 访问原文</a>')
    link_btns.append(f'                <a href="{esc(hn_url)}" class="link-btn" target="_blank">💬 查看讨论</a>')
    links_html = "\n".join(link_btns)
    return f"""        <article class="card tier-{tier_for(rank)}">
            <span class="rank">No.{rank:02d}</span>
            <span class="title-en">{esc(article.get('title'))}</span>
            <div class="title-zh">{esc(summary.get('title_zh'))}</div>
            <div class="meta">
                <span class="score">{esc(article.get('score', 0))} 分</span>
                <span>{esc(article.get('descendants', 0))} 条评论</span>
                <span>作者: {esc(article.get('by'))}</span>
            </div>
            <div class="summary">
                {esc(summary.get('summary'))}
            </div>
{comments_block}            <div class="links">
{links_html}
            </div>
        </article>"""


def render_html(ctx: ReportContext) -> str:
    template = template_path(ctx.config).read_text(encoding="utf-8")
    topics_inline = (
        f'<span class="sep">·</span><span class="topics-inline">{esc("聚焦：" + " · ".join(ctx.topics))}</span>'
        if ctx.topics else ""
    )
    replacements = {
        "{{REPORT_TITLE}}": esc(ctx.title),
        "{{REPORT_DATE}}": esc(ctx.report_date),
        "{{GENERATION_TIME}}": esc(ctx.fetch_display),
        "{{MASTHEAD_DATE}}": esc(ctx.masthead_date),
        "{{EDITION}}": esc(ctx.edition),
        "{{LUNAR_TAG_BLOCK}}": f'<p class="lunar-tag">{esc(ctx.lunar)}</p>' if ctx.lunar else "",
        "{{ARTICLE_COUNT}}": str(len(ctx.items)),
        "{{TOTAL_COMMENTS}}": str(ctx.total_comments),
        "{{TOPICS_INLINE}}": topics_inline,
        "{{SOURCE_FOOTER}}": esc(ctx.footer),
        "{{ARTICLES_HTML}}": "\n\n".join(card_html(r, a, s) for r, a, s in ctx.items),
    }
    for key, value in replacements.items():
        template = template.replace(key, value)
    return template


# ---------------------------------------------------------------- Markdown

def md_text(value) -> str:
    return str(value or "").replace("\n", " ").strip()


def render_markdown(ctx: ReportContext) -> str:
    head = " · ".join(p for p in (ctx.masthead_date, ctx.edition) if p)
    meta = [p for p in (ctx.lunar, f"{len(ctx.items)} 篇文章", f"{ctx.total_comments} 条评论") if p]
    if ctx.topics:
        meta.append("聚焦：" + " · ".join(ctx.topics))
    lines = [f"# {ctx.title}", "", f"**{head}**" if head else "", "", "> " + " · ".join(meta), ""]
    for rank, article, summary in ctx.items:
        hn_url = article.get("hn_url") or f"https://news.ycombinator.com/item?id={article['id']}"
        links = f"[讨论]({hn_url})"
        if article.get("url") and article.get("url") != hn_url:
            links = f"[原文]({article['url']}) | " + links
        lines += [
            "---",
            "",
            f"## No.{rank:02d} {md_text(summary.get('title_zh'))}",
            "",
            f"*{md_text(article.get('title'))}*",
            "",
            f"🔥 {article.get('score', 0)} 分 · 💬 {article.get('descendants', 0)} 条评论 · 👤 {md_text(article.get('by'))} · {links}",
            "",
            md_text(summary.get("summary")),
            "",
        ]
        comments = summary.get("comments_summary") or []
        if comments:
            lines.append("**评论精华**")
            lines.append("")
            lines += [f"- {md_text(c)}" for c in comments]
            lines.append("")
    lines += ["---", "", f"*{ctx.footer} · 抓取于 {ctx.fetch_display}*", ""]
    return "\n".join(lines)


def run(run_dir: Path, config: dict) -> dict:
    ctx = ReportContext(run_dir, config)
    html_path = run_dir / HTML_FILE
    html_path.write_text(render_html(ctx), encoding="utf-8")
    result = {"html": str(html_path), "articles": len(ctx.items), "edition": ctx.edition}
    if config["report"].get("markdown", True):
        md_path = run_dir / MARKDOWN_FILE
        md_path.write_text(render_markdown(ctx), encoding="utf-8")
        result["markdown"] = str(md_path)
    log(f"✅ {HTML_FILE}: {len(ctx.items)} cards · {ctx.edition}", "render")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_common_args(parser)
    args = parser.parse_args()
    config, _ = load_config(args.config)
    print(json.dumps(run(Path(args.run_dir).expanduser().resolve(), config), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
