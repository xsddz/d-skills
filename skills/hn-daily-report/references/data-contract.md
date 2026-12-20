# 数据契约与目录布局

## 运行目录结构

每次执行 `scripts/pipeline.py` 会在数据目录（`config.json` 的 `data_dir`，默认 `~/hn-daily`）下创建一个时间戳目录，同一期的原始数据、摘要、渲染产物和运行清单保存在一起，互不覆盖：

```text
~/hn-daily/
├── latest -> 2026-12-18-194530
└── 2026-12-18-194530/
    ├── hn_data.json       # 原始抓取快照（不截断）
    ├── summaries.json     # 逐篇摘要与评论精华
    ├── topics.json        # 当日聚焦主题词（可选）
    ├── report.html        # 报纸风格 HTML 日报
    ├── report.md          # Markdown 概览（可选）
    ├── report.png         # 整页截图（可选）
    └── run.json           # 本次运行状态与文件清单
```

目录名格式 `YYYY-MM-DD-HHMMSS` 使用 `config.json` 的 `timezone`；其中的 `HHMMSS` 与报头期号（`第 HHMMSS 期`）保持一致。

## `hn_data.json`（`schema_version: 2`）

顶层字段：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `schema_version` | int | 当前为 `2` |
| `source` | object | `{site, api, list, top_n}` |
| `fetch_time` | str | ISO 8601 带时区时间戳，如 `"2026-12-18T19:45:30+08:00"` |
| `fetch_time_display` | str | 展示用字符串，如 `"2026-12-18 19:45:30 北京时间"` |
| `timezone` | str | 配置的 IANA 时区名 |
| `fetch_stats` | object | `{total, body_ok, body_self_post, body_skipped, body_failed, comments_fetched, comments_reported, comments_via_algolia, comments_via_firebase}` |
| `articles` | list | 按榜单原始顺序排列的帖子数组 |

`articles[]` 元素字段：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `rank` | int | 榜单序号（从 1 开始，对应报面 `No.NN`） |
| `id` | int | HN item ID |
| `type` | str | 通常为 `"story"` |
| `title` | str | 英文原标题 |
| `url` | str | 原文链接；无外链时退回 `hn_url` |
| `hn_url` | str | `https://news.ycombinator.com/item?id=<id>` |
| `score` | int | 抓取时的点赞数 |
| `by` | str | 发帖作者 |
| `time` | int\|null | 发帖 Unix 秒级时间戳 |
| `descendants` | int | HN 上报的总评论数 |
| `story_text` | str | Ask HN / Show HN 等主贴自述文本（已转纯文本） |
| `article_body` | str | 抽取的完整正文（不截断）；自述帖为 `story_text` |
| `body_status` | str | `ok` / `self_post` / `skipped` / `failed` |
| `comments_source` | str | 评论获取来源：`algolia` / `firebase` / `none` |
| `comments` | list | 完整评论列表（按广度优先顺序排列，顶层按 HN 排名排序，不截断） |

`comments[]` 元素字段：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | int | 评论 ID |
| `parent` | int\|null | 父评论或主贴 ID |
| `author` | str | 评论作者（已删除时为 `[deleted]`） |
| `time` | int\|null | Unix 秒级时间戳 |
| `text` | str | 清洗后的纯文本，保留真实链接 `href` |
| `text_html` | str | HN API 返回的原始 HTML |
| `kids` | list[int] | 子评论 ID 列表（保持 HN 原始排序） |
| `deleted` | bool | 是否已删除 |
| `dead` | bool | 是否已标记 dead |
| `depth` | int | 评论深度（顶层评论为 `0`） |

## `summaries.json`

与 `articles` 保持相同顺序的数组，**每篇都必须有**（渲染前会校验，缺篇会列出 id 并报错）：

```json
{
  "id": 50947153,
  "title_zh": "中文标题",
  "summary": "约 250 字中文摘要",
  "comments_summary": ["观点一", "观点二"]
}
```

撰写要求（Agent 写或脚本调用 AI 写都遵循同一标准）：

- `title_zh`：简洁准确的中文标题，不硬翻；`Show HN: X` 译为「展示：X」或具体描述，`Ask HN` 同理。
- `summary`：250 字左右，基于正文（无正文时基于标题和评论推断并说明）概括核心观点、关键事实与争议焦点。
- `comments_summary`：最多 5 条、每条 50 字以内，反映社区不同视角；评论稀少或无信息量时给 `[]`，不要用「讨论较少」等占位文字凑数。
- 字符串内引用一律用「」，不用英文双引号。

脚本调用 AI 时，单篇多次重试仍失败会写入占位摘要并附加 `"failed": true`；`comments_summary` 为空数组时，HTML 与 Markdown 自动跳过评论精华区块。

## `topics.json`

```json
{"topics": ["AI 模型", "网络安全", "开源软件"]}
```

3 个 2–6 字的具体方向词（不要「技术」这类泛词，彼此要有差异）。可选产物，缺失时报头省略“聚焦”段落。

## `run.json`

记录本次运行的完整元信息，供脚本、定时任务或 Agent 追踪排查：

```json
{
  "run_dir": "/path/to/2026-12-18-194530",
  "config_file": "/path/to/hn-daily-report/config.json",
  "llm_backend": "agent (the executing agent writes summaries.json / topics.json)",
  "started_at": "2026-12-18T19:45:30+08:00",
  "finished_at": "2026-12-18T19:46:22+08:00",
  "status": "ok",
  "steps": {
    "fetch": {"status": "ok", "seconds": 41.2, "result": {}},
    "summarize": {"status": "ok", "seconds": 120.5, "result": {}}
  },
  "files": {
    "data": ".../hn_data.json",
    "summaries": ".../summaries.json",
    "topics": ".../topics.json",
    "html": ".../report.html",
    "markdown": ".../report.md",
    "png": ".../report.png"
  }
}
```

`status` 取值：
- `ok`：所有启用步骤成功（退出码 `0`）
- `partial`：仅 `screenshot` 失败，HTML/Markdown/JSON 均有效（退出码 `3`）
- `awaiting_summaries`：摘要方式为 `agent`，等待 Agent 写入 `summaries.json` / `topics.json`（退出码 `4`）
- `failed`：`fetch`、`summarize` 或 `render` 失败（退出码 `1`）
