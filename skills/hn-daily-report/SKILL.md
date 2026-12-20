---
name: hn-daily-report
description: 生成 Hacker News 中文日报：抓取 Top N 帖子的完整原文与全部评论，生成中文标题、摘要、评论精华与当日主题，渲染报纸风格 HTML、Markdown 与整页 PNG，并保存每一期的原始数据；也支持基于已有日报对单帖深挖。Use when the user asks for an HN / Hacker News daily report, digest, 热榜, 中文摘要, or wants to dig into a story from a generated report.
compatibility: Requires Python 3.9+, network access to news.ycombinator.com / hn.algolia.com, and a Chromium-based browser (Playwright recommended) for the PNG.
---

# Hacker News 中文日报

脚本负责确定性工作（抓取、校验、渲染、截图），摘要与主题由 Agent 撰写，或交给配置好的 AI 命令批量生成。

## 首次使用：初始化

检查技能目录下是否有 `config.json`：

- **没有** → 先问用户两件事，再按 `assets/config.example.json` 写出 `config.json`：
  1. 数据存放目录（默认 `~/hn-daily`）；
  2. 摘要方式：**由 Agent 直接写**（默认，无需配置）／指定一个 AI 命令（如 `di ask --no-session`，适合一次处理全部帖子或无人值守）／OpenAI 兼容接口。
  用户不想配置时直接用默认值继续。
- **有** → 直接使用。字段说明见 [references/configuration.md](references/configuration.md)，仅在用户要改配置时读取。

依赖：`pip install -r requirements.txt`；截图再执行 `python3 -m playwright install chromium`。

## 生成日报

```bash
python3 scripts/pipeline.py                 # 抓取 Top 30，按 config 的摘要方式继续
python3 scripts/pipeline.py --top-n 10      # 少量试跑
python3 scripts/pipeline.py --no-screenshot # 不截图
```

**摘要方式为 agent（默认）时**，脚本抓取完成后以退出码 `4`、状态 `awaiting_summaries` 停下，并给出 `run_dir`：

1. 读 `<run_dir>/hn_data.json`（30 篇完整正文与评论，约数 MB，需分批读取或交给子 Agent 并行）。
2. 写 `<run_dir>/summaries.json`：每篇 `{id, title_zh, summary, comments_summary}`，格式与要求见 [references/data-contract.md](references/data-contract.md)。
3. 写 `<run_dir>/topics.json`：`{"topics": [3 个 2–6 字主题词]}`。
4. `python3 scripts/pipeline.py --run-dir <run_dir> --from render`：脚本会先校验摘要，缺篇或字段不合法会列出具体 id，修正后重跑。

**摘要方式为 command / openai 时**，一条命令跑完全程（CLI 约 7–30 分钟，HTTP 接口约 1–3 分钟），耗时长时以后台任务运行。

stdout 最后一行是结果 JSON：`{"status", "run_dir", "files"}`。退出码：`0` 成功，`3` 仅截图失败（HTML 与数据可用），`4` 等待 Agent 写摘要，`1` 失败。

## 记忆与数据

`data_dir` 下每期一个 `YYYY-MM-DD-HHMMSS/` 目录，`latest` 指向最新一期，默认永久保留：

```text
<data_dir>/
├── latest -> 2026-12-18-191000
└── 2026-12-18-191000/
    ├── hn_data.json     原始数据：元数据 + 完整正文 + 完整评论树
    ├── summaries.json   每篇中文标题 / 摘要 / 评论精华
    ├── topics.json      当日主题词
    ├── report.html / report.md / report.png
    └── run.json         各步骤状态、耗时、文件路径
```

利用历史：撰写摘要前可读上一期 `summaries.json`，同一 `id` 再次上榜时沿用已有的 `title_zh`，保持译名一致。

## 单帖深挖

用户指定日报中的某一帖（「第 3 条」「展开 XXX」）时，读结构化数据，不解析 HTML：

```bash
python3 scripts/story_context.py --rank 3
python3 scripts/story_context.py --title "SQLite" --run 2026-12-18-191000
python3 scripts/story_context.py --id 4242424 --refresh-comments
```

之后按 [references/deep-dive.md](references/deep-dive.md) 输出材料导读或分享稿。

## 踩坑提醒（Gotchas）

- **评论时间口径**：`hn_data.json` 是抓取时刻的快照；`--refresh-comments` 拿到的是当前评论树（不含已删除评论）。引用分数、评论数时注明是哪个时刻的数据，不要混用。
- **评论里的链接**：HN 页面显示的链接会被截断，引用时以数据中的真实 `href` 为准。
- **摘要 JSON 里的引号**：字符串内引用一律用「」，不用英文双引号，否则 JSON 会坏。
- **交付截图前**：确认 `report.png` 属于本次 `run_dir`，并查看确认不是浏览器错误页；Linux 上 snap 版 Chromium 常截图失败，见 [references/troubleshooting.md](references/troubleshooting.md)。
- **不要手工拼表格**：用户要日报时跑完整流程；只调 API 拿到的元数据没有正文、评论和摘要。
- **模型 ≠ 对话模型**：`command` / `openai` 模式用的是 `config.json` 里的模型，与当前对话模型无关。
- **改动前先确认**：修改 `config.json`、模板或脚本前，先向用户说明改什么、为什么，确认后再改。

## 参考文档（按需读取）

- [references/configuration.md](references/configuration.md)：初始化或修改 `config.json` 时
- [references/data-contract.md](references/data-contract.md)：撰写 `summaries.json` / `topics.json` 或解析运行产物时
- [references/deep-dive.md](references/deep-dive.md)：单帖深挖时
- [references/template-design.md](references/template-design.md)：修改报纸模板 `assets/newspaper.html` 时
- [references/troubleshooting.md](references/troubleshooting.md)：截图、AI 调用或抓取出错时
