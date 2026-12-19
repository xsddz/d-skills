# 配置参考

## 查找优先级

配置文件按以下顺序查找，命中第一个后与内置默认值深度合并（只需写需要覆盖的键）：

1. `--config <path>` 命令行参数
2. 环境变量 `HN_DAILY_CONFIG`
3. `$XDG_CONFIG_HOME/hn-daily-report/config.toml`（默认 `~/.config/hn-daily-report/config.toml`，推荐，便于版本升级技能时不丢配置）
4. `<skill 目录>/config.toml`
5. 内置默认值（见 `scripts/common.py::DEFAULT_CONFIG`）

输出根目录优先级：`--output-root` > 环境变量 `HN_DAILY_OUTPUT` > `[output].root`（默认 `~/hn-daily`）。

## LLM 后端配置

数据抓取并发（`[fetch].story_concurrency`）与 LLM 调用并发（`[llm].parallel_workers`）相互独立，避免 IO 抓取和 LLM 限流互相干扰。摘要（`summarize.py`）和主题词抽取（`topics.py`）共用同一个 `[llm]` 配置。

### 方式一：命令行后端（`backend = "command"`）

所有命令均以 `argv` 数组直接执行（`shell=False`），不经过 shell 展开。推荐使用 `prompt_mode = "stdin"`，不受操作系统命令行参数长度上限限制。

| `prompt_mode` | 行为 |
| --- | --- |
| `stdin` | 通过标准输入传入完整 prompt（推荐） |
| `file` | 写入临时 UTF-8 文件，将 `argv` 中的 `{prompt_file}` 替换为文件路径（若未写占位符则追加到末尾） |
| `arg` | 将 `argv` 中的 `{prompt}` 替换为 prompt 内容（若未写则追加到末尾；长正文 + 长评论可能触发 `Argument list too long`） |

常见 CLI 示例：

```toml
# Claude Code
[llm]
backend = "command"
parallel_workers = 2

[llm.command]
argv = ["claude", "-p"]
prompt_mode = "stdin"
```

```toml
# Codex CLI
[llm.command]
argv = ["codex", "exec", "-"]
prompt_mode = "stdin"
```

```toml
# Gemini CLI
[llm.command]
argv = ["gemini"]
prompt_mode = "stdin"
```

```toml
# Simon Willison 的 llm CLI
[llm.command]
argv = ["llm", "-m", "gpt-4o-mini"]
prompt_mode = "stdin"
```

```toml
# 本地 Ollama
[llm]
parallel_workers = 1

[llm.command]
argv = ["ollama", "run", "qwen2.5:14b"]
prompt_mode = "stdin"
```

```toml
# 需要通过文件或参数传 prompt 的自定义脚本 / CLI
[llm.command]
argv = ["my-llm-wrapper", "--prompt-file", "{prompt_file}"]
prompt_mode = "file"
strip_first_line = false
env = { MY_MODEL = "fast" }
```

### 方式二：OpenAI 兼容 HTTP 接口（`backend = "openai"`）

直接请求 `<base_url>/chat/completions`，无 CLI 启动冷开销，速度通常显著快于 CLI 后端。支持 OpenAI、DeepSeek、OpenRouter、Azure 代理、vLLM、LM Studio、Ollama（`/v1`）等兼容服务。

```toml
[llm]
backend = "openai"
timeout_seconds = 180
parallel_workers = 4
max_retries = 2

[llm.openai]
base_url = "https://api.openai.com/v1"
model = "gpt-4o-mini"
api_key_env = "OPENAI_API_KEY"   # 仅填写环境变量名，不要在配置文件里写明文 key
temperature = 0.3
# extra_headers = { "HTTP-Referer" = "https://example.com" }
# extra_body = { max_tokens = 2000 }
```

连接本地无鉴权服务（如 Ollama / vLLM）时，可将 `api_key_env = ""`：

```toml
[llm]
backend = "openai"
parallel_workers = 2

[llm.openai]
base_url = "http://127.0.0.1:11434/v1"
model = "qwen2.5:14b"
api_key_env = ""
```

## 全部配置项说明

| 分组 | 键 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `llm` | `backend` | `"command"` | `command` 或 `openai` |
| `llm` | `timeout_seconds` | `300` | 单次 LLM 调用超时（秒） |
| `llm` | `parallel_workers` | `2` | LLM 并发数；遇限流/超时可降为 1 |
| `llm` | `max_retries` | `2` | 单篇摘要失败后重试次数（指数退避） |
| `llm.command` | `argv` | `["claude", "-p"]` | 命令参数数组 |
| `llm.command` | `prompt_mode` | `"stdin"` | `stdin` / `file` / `arg` |
| `llm.command` | `strip_first_line` | `false` | 剥离 stdout 首行（仅用于会输出元信息首行的 CLI） |
| `llm.command` | `env` | `{}` | 追加到子进程的环境变量 |
| `llm.openai` | `base_url` | `"https://api.openai.com/v1"` | 接口根地址 |
| `llm.openai` | `model` | `""` | 模型名（使用 `openai` 后端时必填） |
| `llm.openai` | `api_key_env` | `"OPENAI_API_KEY"` | 读取 Bearer Token 的环境变量名；空串表示不带鉴权头 |
| `llm.openai` | `temperature` | `0.3` | 采样温度 |
| `llm.openai` | `extra_headers` | `{}` | 附加 HTTP 请求头 |
| `llm.openai` | `extra_body` | `{}` | 合并到请求 JSON 的附加字段 |
| `fetch` | `list` | `"topstories"` | `topstories` / `beststories` / `newstories` / `askstories` / `showstories` |
| `fetch` | `top_n` | `30` | 抓取文章数 |
| `fetch` | `comment_source` | `"auto"` | `auto`（优先 Algolia 单次拉树，按 Firebase 顶层排序，失败或未索引时自动回退 Firebase）/ `firebase` / `algolia` |
| `fetch` | `story_concurrency` | `8` | 故事+正文抓取并发 |
| `fetch` | `comment_concurrency` | `10` | Firebase 递归抓评论时的单层并发 |
| `fetch` | `hn_timeout` | `10` | 单个 HN Firebase API 请求超时（秒） |
| `fetch` | `algolia_timeout` | `30` | 单个 Algolia 评论树请求超时（秒） |
| `fetch` | `url_timeout` | `20` | 单个文章正文请求超时（秒） |
| `fetch` | `user_agent` | `"Mozilla/5.0 ..."` | HTTP User-Agent |
| `content` | `skip_url_domains` | `github.com` 等 6 个 | 跳过正文抽取的域名（含子域名） |
| `content` | `skip_url_extensions` | `.pdf` 等 5 个 | 跳过正文抽取的 URL 后缀 |
| `summarize` | `summary_chars` | `250` | 目标中文摘要字数 |
| `summarize` | `comments_summary_count` | `5` | 每篇评论精华上限条数 |
| `summarize` | `max_prompt_chars` | `0` | 传入 LLM 的材料字符上限；`0` 表示不截断。超限时优先保留正文和浅层评论 |
| `topics` | `enabled` | `true` | 是否抽取当日聚焦主题词 |
| `topics` | `count` | `3` | 主题词数量 |
| `topics` | `timeout_seconds` | `120` | 主题词抽取超时（秒） |
| `report` | `title` | `"The Hacker Daily"` | 报头主标题 |
| `report` | `timezone` | `"Asia/Shanghai"` | IANA 时区名，决定日期、期号与运行目录名 |
| `report` | `timezone_label` | `""` | 时间显示标签，留空按时区自动映射（如 `Asia/Shanghai` → `北京时间`） |
| `report` | `show_lunar` | `true` | 是否显示农历/节气行（需安装 `cnlunar`，未安装自动隐藏） |
| `report` | `template` | `""` | 自定义 HTML 模板路径，留空使用内置 `templates/newspaper.html` |
| `report` | `markdown` | `true` | 是否同时生成 `report.md` |
| `report` | `footer` | `"news.ycombinator.com"` | 页脚来源文字 |
| `screenshot` | `enabled` | `true` | 是否生成 `report.png` |
| `screenshot` | `engine` | `"auto"` | `auto`（先 Playwright 后 Chrome CLI）/ `playwright` / `chrome` |
| `screenshot` | `chrome_binary` | `"auto"` | 浏览器绝对路径或 `"auto"` |
| `screenshot` | `viewport_width` | `1200` | 视口宽度（px） |
| `screenshot` | `max_height` | `40000` | Chrome CLI 模式初始视口高度（px），截图后自动裁掉底部纯色背景 |
| `screenshot` | `device_scale_factor` | `1` | 缩放倍率（设为 `2` 可生成 Retina 高清图，文件体积更大） |
| `screenshot` | `timeout_seconds` | `180` | 截图超时（秒） |
| `output` | `root` | `"~/hn-daily"` | 每次运行目录的父目录 |
| `output` | `keep_runs` | `0` | `0` 保留全部历史；`>0` 仅保留最近 N 次运行 |
| `output` | `update_latest_link` | `true` | 更新 `<root>/latest` 符号链接指向最新一次运行 |
| `archive` | `dir` | `""` | 非空时将 `report.html` 复制为 `<dir>/<run_name>.html` |
| `archive` | `post_hook` | `""` | 渲染完成后执行的 shell 命令（超时 120s，失败不中断主流程） |

## `archive.post_hook` 环境变量

配置 `[archive].post_hook` 后，命令执行时会注入以下环境变量，可用于对接笔记库同步、静态站点构建或消息推送：

- `HN_DAILY_RUN_DIR`：本次运行目录绝对路径
- `HN_DAILY_HTML`：`report.html` 路径
- `HN_DAILY_MARKDOWN`：`report.md` 路径
- `HN_DAILY_PNG`：`report.png` 路径（未截图时可能不存在）
- `HN_DAILY_DATA`：`hn_data.json` 路径
