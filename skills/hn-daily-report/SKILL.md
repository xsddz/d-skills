---
name: hn-daily-report
description: 生成 Hacker News 中文日报：抓取 Top N 帖子的完整原文与全部评论，逐篇调用可配置的 LLM（任意 CLI 或 OpenAI 兼容接口）生成中文标题、摘要和评论精华，渲染报纸风格 HTML、Markdown 与整页 PNG，并保留每次的原始抓取数据；也支持基于日报对单帖深挖。Use when the user asks for an HN / Hacker News daily report, digest, 热榜, 中文摘要, wants to schedule one, or wants to dig into a story from a generated report.
---

# Hacker News 中文日报

抓取 HN 榜单 → 正文（trafilatura）+ 完整评论树 → 逐篇 LLM 中文摘要与评论精华 → 当日主题词 → 报纸风格 HTML / Markdown → 整页 PNG。每次运行的产物（含原始数据）都保存在独立目录中。

## 何时使用

- 用户要求“生成 / 跑一次 HN 日报”“看看 HN 今天 Top 30”“Hacker News 中文摘要 / 热榜”。
- 用户要定时生成 HN 日报 → 另见 [references/scheduling.md](references/scheduling.md)。
- 用户从已生成的日报中挑选某一帖，希望查看原文和评论或继续深挖 → 见下文“单帖深挖”。

不适用：只询问某一条 HN 的具体事实时，不必跑整条 pipeline（耗时 10 分钟以上）。可以直接查询该帖，或用 `story_context.py` 读取已有日报的数据。

## 前提

- Python 3.9+（3.11 以下需要 `tomli`）。依赖：`pip install -r requirements.txt`（`requests`、`trafilatura`、`Pillow`；可选 `cnlunar`、`playwright`）。
- 一个可用的 LLM 后端，默认使用 `claude -p`（prompt 通过 stdin 传入）。切换到其他 CLI 或 OpenAI 兼容接口见 [references/configuration.md](references/configuration.md)。
- 截图需要 Chromium 内核浏览器：推荐 `python3 -m playwright install chromium`，也会自动探测系统已安装的 Chrome / Edge。

首次使用时，把 `config.example.toml` 复制为 `~/.config/hn-daily-report/config.toml`，按需修改 LLM 与输出目录。

## 运行

```bash
python3 scripts/pipeline.py                     # 完整流程（路径相对本 Skill 目录）
python3 scripts/pipeline.py --top-n 10          # 少量试跑
python3 scripts/pipeline.py --no-screenshot     # 只出 HTML / Markdown
python3 scripts/pipeline.py --run-dir latest --from render   # 复用已有数据，只重新渲染和截图
```

常用参数：`--config`、`--output-root`、`--list {topstories,beststories,newstories,askstories,showstories}`、`--workers`、`--to <step>`、`--no-topics`、`--emit-media-line`（在最后一行输出 `MEDIA:<png>`，供依赖该协议的聊天网关投递）。

**交互式 Agent 免配外部 LLM 模式**：如果当前环境没有配置可用的外部 LLM CLI 或 API key，可以直接由当前 Agent 承担摘要和主题词步骤，渲染与截图仍由脚本完成（不要手写 HTML）：

1. 抓取原始数据：`python3 scripts/pipeline.py --to fetch`（记下输出的 `run_dir`）。
2. 读取 `<run_dir>/hn_data.json`（每篇完整正文与评论，篇数较多时可分批或并行子 Agent 处理），严格按 [references/data-contract.md](references/data-contract.md) 写出 `<run_dir>/summaries.json` 与 `<run_dir>/topics.json`。
3. 渲染并截图：`python3 scripts/pipeline.py --run-dir <run_dir> --from render`。

**耗时**：抓取约 30 秒，摘要约 10–30 分钟（取决于 LLM 速度与 `parallel_workers`），截图约 10 秒。Agent 支持时应以后台任务运行并在完成后通知，避免前台超时。

**输出**：进度写到 stderr；stdout 最后输出一行 JSON：`{"status": "ok|partial|failed", "run_dir": ..., "files": {...}}`。退出码 0 = 成功，3 = 仅截图失败（HTML/数据可用），1 = 失败。

## 产物与数据保留

```text
<output.root, 默认 ~/hn-daily>/
├── latest -> 2026-12-18-191000
└── 2026-12-18-191000/
    ├── hn_data.json     原始抓取：元数据 + 完整正文 + 完整评论树（不截断）
    ├── summaries.json   每篇的中文标题 / 摘要 / 评论精华
    ├── topics.json      当日聚焦主题词
    ├── report.html      报纸风格日报
    ├── report.md        Markdown 版概览（适合直接贴进聊天）
    ├── report.png       整页截图
    └── run.json         运行清单：各步骤状态、耗时、错误、文件路径
```

默认保留全部历史（`output.keep_runs = 0`）。字段定义见 [references/data-contract.md](references/data-contract.md)。

## 交付前检查

1. `status` 为 `ok`；若为 `partial`，HTML 和数据仍然有效，可按 [references/troubleshooting.md](references/troubleshooting.md) 修复截图后执行 `--run-dir <run> --from screenshot`。
2. 发送图片前确认 `report.png` 属于本次 `run_dir`，并查看图片确认不是浏览器错误页。
3. 生成、验证、发送必须串行完成，不要在文件仍在写入时发送。

## 单帖深挖

用户指定日报中的某一帖（如“第 3 条”“展开 XXX 那篇”）时，读取**结构化数据**，不要解析 HTML：

```bash
python3 scripts/story_context.py --rank 3                       # 最新一次运行的第 3 条
python3 scripts/story_context.py --title "SQLite" --run 2026-12-18-191000
python3 scripts/story_context.py --id 4242424 --refresh-comments --format json -o /tmp/story.json
```

输出包含快照元数据、日报摘要、完整正文和按楼层嵌套的全部评论。`--refresh-comments` 会额外拉取当前的评论树，并与快照分别标注时间。之后按 [references/deep-dive.md](references/deep-dive.md) 输出材料导读、详情文档或长文。

## 规则

- 用户要日报时，直接运行 pipeline；不要手工调用 API 拼表格（那样没有正文、评论和摘要）。
- 修改配置、模板或 LLM 后端前，先向用户说明改动内容、原因和预期效果，确认后再改。
- 不要在回复或日志中回显 API key；key 只从环境变量读取（`llm.openai.api_key_env`）。
- 用户说“模型已经切换”时，不要假定日报也会跟着切换：日报使用的是配置里的 `[llm]`，先读配置并报告实际后端。
- 改模板配色或结构前，先读 [references/template-design.md](references/template-design.md)。

## 参考

- [references/configuration.md](references/configuration.md)：配置查找顺序、全部配置项、LLM 后端示例、post_hook 环境变量
- [references/data-contract.md](references/data-contract.md)：运行目录与 JSON 字段
- [references/deep-dive.md](references/deep-dive.md)：单帖深挖工作流与详情文档模板
- [references/template-design.md](references/template-design.md)：报纸风格模板的设计原则与占位符
- [references/troubleshooting.md](references/troubleshooting.md)：截图、LLM、抓取常见问题
- [references/scheduling.md](references/scheduling.md)：cron、launchd、Agent 定时任务
