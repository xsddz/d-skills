# 排障指南

## 1. 截图阶段失败（pipeline 退出码 `3`，`status = "partial"`）

仅截图失败时，`hn_data.json`、`summaries.json`、`report.html`、`report.md` 均已就绪，**无需重跑整条 pipeline**。修复浏览器环境后直接补跑截图即可：

```bash
python3 scripts/pipeline.py --run-dir latest --from screenshot
```

### 找不到浏览器或 Playwright 未安装浏览器二进制

`screenshot.py` 在 `engine = "auto"` 下按以下顺序尝试：
1. Playwright 自带 Chromium（`~/.cache/ms-playwright` 或 macOS `~/Library/Caches/ms-playwright`）
2. Playwright 调用系统 Chrome（`channel="chrome"`）
3. Chrome / Chromium CLI（优先 Playwright 缓存，其次系统应用目录，最后 `PATH`）

推荐安装独立的 Playwright Chromium（避免系统 snap 隔离问题）：

```bash
python3 -m playwright install chromium
# 空间较紧时也可只装 headless shell（体积更小）：
python3 -m playwright install chromium-headless-shell
```

磁盘空间参考：完整 Playwright Chromium 约占 500–700 MB。也可在 `config.json` 中显式指定已有浏览器路径：

```json
{"advanced": {"screenshot": {"chrome_binary": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"}}}
```

### Linux 上 snap Chromium 权限隔离（`ERR_ACCESS_DENIED` / 截图未生成）

Ubuntu 等发行版自带的 `/snap/bin/chromium` 受 snap confinement 限制，在 `/root/...` 等路径下可能：
- 报 `Failed to write file ... Permission denied` 或静默退出不写文件；
- 读取 `file:///...` 得到 Chrome 错误页（`Access to the file was denied`）。

**推荐修复**：安装 Playwright Chromium（见上文），或把 `data_dir` 放到普通用户主目录可见路径。

**临时恢复（仅剩 snap Chromium 可用时）**：将 `report.html` 复制到 snap 私有临时目录再截图并拷回：

```bash
SNAPTMP=/tmp/snap-private-tmp/snap.chromium/tmp
RUN_DIR=~/hn-daily/latest

mkdir -p "$SNAPTMP"
cp "$RUN_DIR/report.html" "$SNAPTMP/report.html"
rm -f "$SNAPTMP/report.png" "$RUN_DIR/report.png"

/snap/bin/chromium --headless --no-sandbox --disable-gpu --disable-dev-shm-usage \
  --window-size=1200,40000 --screenshot=/tmp/report.png file:///tmp/report.html

cp "$SNAPTMP/report.png" "$RUN_DIR/report.png"
python3 -c "import sys; sys.path.insert(0, 'scripts'); from pathlib import Path; from screenshot import trim_bottom, verify_png; p=Path('$RUN_DIR/report.png').resolve(); trim_bottom(p, 40000); print(verify_png(p))"
```

### 底部内容被截断（Chrome CLI 模式）

Chrome CLI 引擎默认使用 40000px 高的窗口截图后自动裁掉底部纯色背景。如果一次渲染文章很多（如 `--top-n 50`）且日志提示 `content reaches the bottom of the 40000px window`，安装 Playwright（真正的整页截图）或用 `advanced.screenshot.max_height` 调高。

## 2. AI 调用问题（`summarizer` 为 `command` / `openai` 时）

### `Argument list too long`（`OSError: [Errno 7]`）

热门帖子可能有数百条评论，拼接后的 prompt 可超过 128 KB（Linux 单参数上限）。解决方式：
1. 保持默认的 stdin 传 prompt（`advanced.llm.command.prompt_mode = "stdin"`），或改用 `file`，避免 `arg`。
2. 模型上下文有限时，设置 `advanced.summarize.max_prompt_chars = 120000`（超限时优先保留正文和浅层评论）。

### 频繁超时或 429 限流

- 将 `advanced.llm.parallel_workers` 降至 `1`，并适当调高 `advanced.llm.timeout_seconds`。
- CLI 每篇都会启动一次进程，有冷启动耗时；追求速度可改用 `summarizer = "openai"` 直连兼容接口。

### 模型在 JSON 中输出裸双引号或 Markdown 代码块

`scripts/llm.py::extract_json_object` 内置 5 层容错（直接解析 → 剥离代码块 → `raw_decode` → 花括号配平 → 字符串内裸引号替换为「」）。偶发单篇失败时会重试 `max_retries` 次；仍失败则写入占位摘要（不中断整份报告）。若**全部文章**均失败，脚本会报错退出以便及时排查配置。

### 环境变量未生效（OpenAI 后端）

提示 `environment variable ... is not set` 时，检查当前 shell 或定时任务脚本是否已 export 对应变量（`llm.openai.api_key_env` 填的是**变量名**，不是密钥值本身）。

## 3. 数据抓取与依赖问题

- **部分文章 `body_status = "failed"` 或 `"skipped"`**：正常现象（防爬站点、PDF、GitHub/YouTube/X 等黑名单域名），摘要阶段会自动基于标题与评论推断，不中断流程。
- **报头没有显示农历**：检查是否安装了 `cnlunar`（`pip install cnlunar`），以及是否在 `advanced.report.show_lunar` 中关闭了农历。
- **渲染时报 `summaries.json is incomplete or invalid`**：按提示补齐缺失的 id 或修正字段后重新执行 `--run-dir <run_dir> --from render`。
- **单篇或几篇 HN API 偶发超时**：`fetch.py` 会跳过超时条目并继续完成剩余抓取，不会卡死整批任务。
