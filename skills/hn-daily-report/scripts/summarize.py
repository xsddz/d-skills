#!/usr/bin/env python3
"""Step 2 · Per-story Chinese summary + comment highlights via the configured LLM.

Reads <run-dir>/hn_data.json, writes <run-dir>/summaries.json.
A story whose LLM call keeps failing gets a placeholder so the report still renders.
"""

from __future__ import annotations

import argparse
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from common import DATA_FILE, SUMMARIES_FILE, add_common_args, list_run_dirs, load_config, log, read_json, write_json
from llm import call_json_with_retries, describe_backend

PLACEHOLDER_PATTERNS = ("讨论较少", "暂无评论", "无评论", "无有价值")
FALLBACK_SUMMARY = "（摘要生成失败，请查看英文原文）"


def _comment_line(comment: dict) -> str:
    return f"- [{comment.get('author')}] (深度{comment.get('depth', 0)}): {comment.get('text', '')}"


def _fit_material(body: str, comments: list[dict], max_chars: int) -> tuple[str, list[str], str]:
    """Trim material to max_chars. Comments are breadth-first, so dropping from the tail
    removes the deepest replies first; the body is cut only if still too long."""
    lines = [_comment_line(c) for c in comments if (c.get("text") or "").strip()]
    if max_chars <= 0:
        return body, lines, ""
    total = len(body) + sum(len(l) + 1 for l in lines)
    if total <= max_chars:
        return body, lines, ""
    body_budget = min(len(body), max(max_chars // 2, max_chars - sum(len(l) + 1 for l in lines)))
    kept_body = body[:body_budget]
    budget = max_chars - len(kept_body)
    kept: list[str] = []
    used = 0
    for line in lines:
        if used + len(line) + 1 > budget:
            break
        kept.append(line)
        used += len(line) + 1
    note = f"（材料过长已截断：正文保留 {len(kept_body)}/{len(body)} 字，评论保留 {len(kept)}/{len(lines)} 条，优先保留浅层评论）"
    return kept_body, kept, note


def previous_titles(run_dir: Path) -> dict[int, str]:
    """Memory: Chinese titles from the most recent earlier run, keyed by story id."""
    for prev in reversed(list_run_dirs(run_dir.parent)):
        if prev.name >= run_dir.name:
            continue
        path = prev / SUMMARIES_FILE
        if not path.exists():
            continue
        try:
            return {
                int(s["id"]): s["title_zh"]
                for s in read_json(path)
                if isinstance(s, dict) and not s.get("failed") and s.get("title_zh")
            }
        except Exception:  # noqa: BLE001 - memory is best-effort
            return {}
    return {}


def build_prompt(article: dict, summary_chars: int, comments_count: int, max_chars: int,
                 previous_title: str = "") -> str:
    body = (article.get("article_body") or "").strip()
    body, comment_lines, trim_note = _fit_material(body, article.get("comments") or [], max_chars)
    comments_text = "\n".join(comment_lines) if comment_lines else "（暂无评论）"

    if body:
        label = "帖子正文" if article.get("body_status") == "self_post" else "原文正文"
        body_block = f"【{label}】（{len(body)} 字）\n{body}"
        body_hint = label
    else:
        body_block = "【原文正文】（无法抓取，请基于标题和评论推断文章内容）"
        body_hint = "标题和评论"

    example_items = ",\n".join(f'    "<评论要点 {i}，50 字以内>"' for i in range(1, comments_count + 1))
    previous_line = (
        f"【此前译名】{previous_title}（该帖此前已上榜；如仍准确请沿用，保持前后一致）\n" if previous_title else ""
    )
    return f"""你是 Hacker News 中文报告编辑。下面是一篇文章的标题、链接、正文和社区评论，请生成结构化中文摘要。
{trim_note}
【文章 ID】{article['id']}
【英文标题】{article.get('title', '')}
{previous_line}【URL】{article.get('url', '')}

{body_block}

【评论】（共 {len(comment_lines)} 条，按讨论层级排序）
{comments_text}

请输出严格的 JSON 对象（不是数组），格式如下：

{{
  "id": {article['id']},
  "title_zh": "<中文标题，简洁准确，不要硬翻>",
  "summary": "<{summary_chars} 字左右中文摘要，基于{body_hint}总结文章核心观点、关键事实和争议焦点>",
  "comments_summary": [
{example_items}
  ]
}}

输出格式硬性要求：
1. 第一个字符必须是 `{{`，最后一个字符必须是 `}}`
2. 不要包 ```json``` 代码块标记，不要输出任何解释、前言、后记
3. 必须能被 Python json.loads() 直接解析为 dict
4. id 必须是整数 {article['id']}（不是字符串）
5. 字符串值内部不能出现未转义的 ASCII 双引号 `"`；引用人名、术语、原文片段时一律使用中文引号「」

内容要求：
- title_zh：中文标题；"Show HN: X" 译为「展示：X」或具体内容描述，"Ask HN: X" 同理
- summary：{summary_chars} 字左右，反映文章核心论点和价值，避免泛泛而谈；有争议或反驳要点也要带上
- comments_summary：根据评论实际质量决定条数，最多 {comments_count} 条，每条 50 字以内中文，反映社区不同视角；
  * 评论丰富有价值时给满 {comments_count} 条
  * 评论质量参差时只给真正有信息量的几条
  * 评论极少或全是灌水时给空数组 []
  * 不要用「讨论较少」「暂无评论」之类的占位文字凑数

直接输出 JSON 对象，不要任何其他内容。
"""


def make_validator(expected_id: int, comments_count: int):
    def validate(summary: dict) -> dict:
        for field in ("id", "title_zh", "summary", "comments_summary"):
            if field not in summary:
                raise ValueError(f"missing field {field!r}")
        if int(summary["id"]) != int(expected_id):
            raise ValueError(f"id mismatch: expected {expected_id}, got {summary['id']}")
        if not isinstance(summary["comments_summary"], list):
            raise ValueError("comments_summary must be a list")
        cleaned = [
            str(c).strip() for c in summary["comments_summary"]
            if c and isinstance(c, str) and not any(p in c for p in PLACEHOLDER_PATTERNS)
        ]
        return {
            "id": int(summary["id"]),
            "title_zh": str(summary["title_zh"]).strip(),
            "summary": str(summary["summary"]).strip(),
            "comments_summary": cleaned[:comments_count],
        }
    return validate


def fallback(article: dict) -> dict:
    return {
        "id": article["id"],
        "title_zh": article.get("title", ""),
        "summary": FALLBACK_SUMMARY,
        "comments_summary": [],
        "failed": True,
    }


def run(run_dir: Path, config: dict) -> dict:
    data_file = run_dir / DATA_FILE
    if not data_file.exists():
        raise FileNotFoundError(f"{data_file} not found; run the fetch step first")
    articles = read_json(data_file)["articles"]
    cfg = config["summarize"]
    summary_chars = int(cfg.get("summary_chars", 250))
    comments_count = int(cfg.get("comments_summary_count", 5))
    max_chars = int(cfg.get("max_prompt_chars", 0) or 0)
    workers = max(1, int(config["llm"].get("parallel_workers", 1)))
    memory = previous_titles(run_dir)
    log(f"{len(articles)} stories · workers={workers} · backend: {describe_backend(config)}"
        f" · {sum(int(a['id']) in memory for a in articles)} seen in previous run", "summarize")

    def one(article: dict) -> dict:
        prompt = build_prompt(article, summary_chars, comments_count, max_chars,
                              previous_title=memory.get(int(article["id"]), ""))
        return call_json_with_retries(
            prompt, config, make_validator(article["id"], comments_count), label=f"story {article['id']}"
        )

    results: dict[int, dict] = {}
    failed: list[int] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(one, a): a for a in articles}
        for done, future in enumerate(as_completed(futures), 1):
            article = futures[future]
            try:
                results[article["id"]] = future.result()
            except Exception as exc:  # noqa: BLE001
                log(f"⚠️  story {article['id']} uses placeholder: {exc}", "summarize")
                results[article["id"]] = fallback(article)
                failed.append(article["id"])
            if done % 5 == 0 or done == len(articles):
                log(f"progress {done}/{len(articles)}", "summarize")

    summaries = [results[a["id"]] for a in articles if a["id"] in results]
    write_json(run_dir / SUMMARIES_FILE, summaries)
    log(f"✅ {SUMMARIES_FILE}: {len(summaries)} summaries, {len(failed)} placeholders", "summarize")
    if failed and len(failed) == len(articles):
        raise RuntimeError("every summary failed; check the LLM backend (see references/troubleshooting.md)")
    return {"total": len(summaries), "failed_ids": failed}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_common_args(parser)
    args = parser.parse_args()
    config, _ = load_config(args.config)
    run(Path(args.run_dir).expanduser().resolve(), config)
    return 0


if __name__ == "__main__":
    sys.exit(main())
