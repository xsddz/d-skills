---
name: hn-daily-report
description: 一条命令生成 Hacker News 中文日报（可无人值守）：抓取 Top N 帖子的完整原文与全部评论，调用配置好的 AI 命令生成中文标题、摘要、评论精华与当日主题，渲染报纸风格 HTML、Markdown 与整页 PNG，并保存每一期的原始数据；也支持基于已有日报对单帖深挖。Use when the user asks for an HN / Hacker News daily report, digest, 热榜, 中文摘要, or wants to dig into a story from a generated report.
compatibility: Requires Python 3.9+, network access to news.ycombinator.com / hn.algolia.com, an AI CLI that reads prompts from stdin (or an OpenAI-compatible API) for summaries, and a Chromium-based browser (Playwright recommended) for the PNG.
---

# Hacker News 中文日报

一条命令跑完全程，可无人值守：脚本抓取原文与评论 → 调用配置好的 AI 命令逐篇生成摘要与主题 → 校验 → 渲染 HTML / Markdown → 截图。

## 首次使用：初始化

检查技能目录下是否有 `config.json`：

- **没有** → 先问用户两件事，再按 `assets/config.example.json` 写出 `config.json`：
  1. **生成摘要用哪个 AI 命令**：任何能从 stdin 读 prompt、输出纯文本的 CLI，如 `["claude", "-p"]`、`["di", "ask", "--no-session"]`、`["codex", "exec", "-"]`；或 OpenAI 兼容接口（`summarizer: "openai"`）。
  2. **数据存放目录**（默认 `~/hn-daily`）。

  写完后用 `python3 scripts/pipeline.py --top-n 2 --no-screenshot` 试跑一次，确认 AI 命令可用。
- **有** → 直接使用。字段说明见 [references/configuration.md](references/configuration.md)，仅在用户要改配置时读取。

依赖：`pip install -r requirements.txt`；截图再执行 `python3 -m playwright install chromium`。

## 生成日报

```bash
python3 scripts/pipeline.py                 # 完整流程：Top 30 → 摘要 → 渲染 → 截图
python3 scripts/pipeline.py --top-n 10      # 少量试跑
python3 scripts/pipeline.py --no-screenshot # 不截图
python3 scripts/pipeline.py --run-dir latest --from render   # 复用已有数据，只重新渲染和截图
```

- **耗时**：CLI 摘要约 7–30 分钟，OpenAI 兼容接口约 1–3 分钟；在 Agent 里运行时用后台任务。
- **无人值守**：外部定时器或 Agent 直接执行上面这条命令即可，不需要任何交互。AI 命令不可用时会在抓取前就报错退出。
- **结果**：stdout 最后一行 JSON `{"status", "run_dir", "files"}`；退出码 `0` 成功，`3` 仅截图失败（HTML 与数据可用），`1` 失败。

### 备选：没有可用 AI 命令时由 Agent 写摘要

`config.json` 中设 `"summarizer": "agent"`，或本次加 `--summarizer agent`。脚本抓取后以退出码 `4`、状态 `awaiting_summaries` 停下并给出 `run_dir`：

1. 读 `<run_dir>/hn_data.json`（约数 MB，分批读取或交给子 Agent 并行）。
2. 写 `<run_dir>/summaries.json` 与 `<run_dir>/topics.json`，格式与要求见 [references/data-contract.md](references/data-contract.md)。
3. `python3 scripts/pipeline.py --run-dir <run_dir> --from render`：脚本先校验摘要，缺篇会列出具体 id。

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

利用历史：生成摘要时会读取上一期 `summaries.json`，同一帖子再次上榜时把已有的 `title_zh` 作为参考传给 AI，保持译名一致（备选的 Agent 方式下由 Agent 自己对照上一期）。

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
- **模型 ≠ 对话模型**：日报用的是 `config.json` 里的 AI 命令或接口，与当前对话模型无关。
- **改动前先确认**：修改 `config.json`、模板或脚本前，先向用户说明改什么、为什么，确认后再改。

## 参考文档（按需读取）

- [references/configuration.md](references/configuration.md)：初始化或修改 `config.json` 时
- [references/data-contract.md](references/data-contract.md)：解析运行产物或（备选方式下）撰写 `summaries.json` / `topics.json` 时
- [references/deep-dive.md](references/deep-dive.md)：单帖深挖时
- [references/template-design.md](references/template-design.md)：修改报纸模板 `assets/newspaper.html` 时
- [references/troubleshooting.md](references/troubleshooting.md)：截图、AI 调用或抓取出错时
