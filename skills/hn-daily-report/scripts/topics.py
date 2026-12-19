#!/usr/bin/env python3
"""Step 3 · Extract the day's focus topics from summaries (best-effort).

Reads <run-dir>/summaries.json, writes <run-dir>/topics.json: {"topics": [...]}.
Never fails the pipeline: on error it logs and writes nothing.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from common import SUMMARIES_FILE, TOPICS_FILE, add_common_args, load_config, log, read_json, write_json
from llm import call_json_with_retries


def build_prompt(summaries: list[dict], count: int) -> str:
    lines = []
    for s in summaries:
        if s.get("failed"):
            continue
        title = (s.get("title_zh") or "").strip()
        if title:
            lines.append(f"- {title}：{(s.get('summary') or '')[:80].strip()}")
    return f"""你是 Hacker News 中文报告编辑。下面是今日 {len(lines)} 篇文章的中文标题和摘要片段。
请抽出当日讨论最聚焦的 {count} 个主题词，反映今天 HN 最热门的话题方向。

要求：
- 每个主题词 2-6 个汉字（可夹带常见英文缩写，如 AI）
- 主题之间应有差异，不要全是同一类
- 用具体的方向名词，不要「技术」「工程」这种泛词
- 例：「AI 编程工具」「安全漏洞」「数据库」「开源项目」「显卡硬件」

【今日文章】
{chr(10).join(lines)}

输出严格的 JSON：
{{"topics": ["主题1", "主题2", "主题3"]}}

直接输出 JSON，不要任何解释、前言、代码块标记。
"""


def run(run_dir: Path, config: dict) -> dict:
    cfg = config["topics"]
    if not cfg.get("enabled", True):
        log("disabled, skipped", "topics")
        return {"skipped": True}
    path = run_dir / SUMMARIES_FILE
    if not path.exists():
        log(f"{SUMMARIES_FILE} missing, skipped", "topics")
        return {"skipped": True}
    summaries = read_json(path)
    count = int(cfg.get("count", 3))

    def validate(obj: dict) -> dict:
        topics = obj.get("topics")
        if not isinstance(topics, list):
            raise ValueError("topics must be a list")
        cleaned = [str(t).strip() for t in topics if str(t).strip()][:count]
        if not cleaned:
            raise ValueError("topics is empty")
        return {"topics": cleaned}

    try:
        result = call_json_with_retries(
            build_prompt(summaries, count), config, validate,
            label="topics", retries=1, timeout=int(cfg.get("timeout_seconds", 120)),
        )
    except Exception as exc:  # noqa: BLE001 - best-effort step
        log(f"⚠️  topic extraction failed (report continues without topics): {exc}", "topics")
        return {"skipped": True, "error": str(exc)}
    write_json(run_dir / TOPICS_FILE, result, indent=None)
    log(f"✅ {result['topics']}", "topics")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_common_args(parser)
    args = parser.parse_args()
    config, _ = load_config(args.config)
    run(Path(args.run_dir).expanduser().resolve(), config)
    return 0


if __name__ == "__main__":
    sys.exit(main())
