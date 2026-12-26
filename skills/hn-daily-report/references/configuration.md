# 配置参考

## 三类信息，各放各的地方

| 类别 | 放在哪 | 内容 |
| --- | --- | --- |
| 初始化配置 | 技能目录下的 `config.json`（首次使用时由 Agent 询问用户后写入；不入库） | 数据目录、摘要方式、时区、报头标题 |
| 记忆与数据 | `data_dir`（默认 `~/hn-daily`，在技能目录之外，升级技能不会丢） | 每一期的原始数据、摘要、日报产物 |
| 单次运行参数 | 命令行参数 | 抓几条、要不要截图、从哪一步继续 |

`config.json` 可选：不存在时全部使用默认值（摘要用 `"claude -p"`）。一条命令跑完全程的前提是配置的 AI 命令或接口可用；不可用时脚本在抓取前就报错退出。

## `config.json` 字段

模板见 `assets/config.example.json`：

| 字段 | 默认值 | 说明 |
| --- | --- | --- |
| `data_dir` | `~/hn-daily` | 每期运行目录的父目录 |
| `summarizer` | `command` | 摘要方式：`command`（脚本调用一个 AI 命令）、`openai`（脚本调用 OpenAI 兼容接口）、`agent`（备选：抓取后停下，由 Agent 写摘要） |
| `command` | `"claude -p"` | `summarizer = command` 时使用；推荐直接写命令字符串（也兼容字符串数组，适合带空格的路径）。prompt 通过 stdin 传入，命令需输出纯文本 |
| `openai` | — | `summarizer = openai` 时使用：`base_url`、`model`、`api_key_env`（只写环境变量名，不写密钥） |
| `timezone` | `Asia/Shanghai` | 决定日期、期号与运行目录名 |
| `title` | `The Hacker Daily` | 报头主标题 |

### 摘要方式怎么选

- **`command`（默认）**：一条命令跑完全程，适合无人值守。任何能从 stdin 读 prompt、输出纯文本的命令都可以，如 `"claude -p"`、`"di ask --no-session"`、`"codex exec -"`。
- **`openai`**：同样一条命令跑完，直连接口、没有 CLI 冷启动，通常更快。本地无鉴权的兼容服务可把 `api_key_env` 设为 `""`。
- **`agent`（备选）**：没有可用 AI 命令时使用。脚本抓取后停下，由交互中的 Agent 写摘要后续跑；不适合无人值守。也可以只在单次运行时用 `--summarizer agent` 临时切换。

## 常见配置示例

### 1. 本机 AI CLI（推荐）

```json
{
  "data_dir": "~/hn-daily",
  "summarizer": "command",
  "command": "di ask --no-session"
}
```

### 2. 调用另一台机器上的 AI CLI（SSH 透传 stdin）

```json
{
  "data_dir": "~/hn-daily",
  "summarizer": "command",
  "command": "ssh -T my-server di ask --no-session"
}
```

### 3. OpenAI 兼容接口（云端 API 或本地 Ollama）

```json
{
  "data_dir": "~/hn-daily",
  "summarizer": "openai",
  "openai": {
    "base_url": "https://api.deepseek.com/v1",
    "model": "deepseek-chat",
    "api_key_env": "DEEPSEEK_API_KEY"
  }
}
```

> 本地 Ollama / vLLM 等无需鉴权的服务，把 `base_url` 改成如 `http://127.0.0.1:11434/v1`，并将 `api_key_env` 设为 `""` 即可。

## 高级覆盖（`advanced`）

内部调优参数都有默认值，一般不需要改。确有需要时，在 `config.json` 里加 `advanced` 对象覆盖对应键（结构同 `scripts/common.py` 的 `DEFAULT_CONFIG`），例如：

```json
{
  "advanced": {
    "llm": {"parallel_workers": 4, "timeout_seconds": 180},
    "summarize": {"max_prompt_chars": 120000},
    "report": {"show_lunar": false},
    "output": {"keep_runs": 60}
  }
}
```

常用的内部键：

| 键 | 默认值 | 说明 |
| --- | --- | --- |
| `llm.parallel_workers` | `2` | 脚本调用 AI 时的并发数；遇限流降为 1 |
| `llm.timeout_seconds` / `llm.max_retries` | `300` / `2` | 单次调用超时与重试次数 |
| `llm.command.prompt_mode` | `stdin` | `stdin` / `file`（命令中 `{prompt_file}` 替换为临时文件）/ `arg`（`{prompt}`，长 prompt 可能超出参数长度上限） |
| `fetch.comment_source` | `auto` | `auto`（Algolia 单次拉树，失败回退 Firebase）/ `firebase` / `algolia` |
| `content.skip_url_domains` | GitHub、YouTube、X 等 | 不抓正文的域名 |
| `summarize.max_prompt_chars` | `0` | 发给 AI 的材料上限，`0` 不截断；超限时优先保留正文与浅层评论 |
| `report.show_lunar` | `true` | 报头农历（需要 `cnlunar`） |
| `report.template` | 空 | 自定义模板路径，留空用 `assets/newspaper.html` |
| `screenshot.engine` | `auto` | `auto` / `playwright` / `chrome` |
| `output.keep_runs` | `0` | `0` 保留全部历史，`>0` 只保留最近 N 期 |
