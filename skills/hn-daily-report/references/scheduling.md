# 定时运行与自动化集成

整条 pipeline 是无交互的纯脚本，适合由系统定时任务或各类 Agent 调度器直接触发。

## 1. Linux cron

先准备一个包装脚本（建议显式激活虚拟环境、导入 API key 等环境变量并记录日志）：

```bash
#!/usr/bin/env bash
set -euo pipefail

export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin"
# 若使用 openai 后端，在这里加载环境变量文件（不要硬编码明文 key）
# set -a && source "$HOME/.config/hn-daily-report/env" && set +a

VENV_PY="$HOME/.venvs/hn-daily/bin/python"
SKILL_DIR="/path/to/d-skills/skills/hn-daily-report"

exec "$VENV_PY" "$SKILL_DIR/scripts/pipeline.py"
```

加入 `crontab -e`（例如每天 16:00 执行）：

```cron
0 16 * * * /path/to/run-hn-daily.sh >> "$HOME/hn-daily/cron.log" 2>&1
```

## 2. macOS launchd

在 `~/Library/LaunchAgents/com.user.hn-daily-report.plist` 创建任务：

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.user.hn-daily-report</string>
  <key>ProgramArguments</key>
  <array>
    <string>/path/to/run-hn-daily.sh</string>
  </array>
  <key>StartCalendarInterval</key>
  <dict>
    <key>Hour</key><integer>16</integer>
    <key>Minute</key><integer>0</integer>
  </dict>
  <key>StandardOutPath</key>
  <string>/tmp/hn-daily.out.log</string>
  <key>StandardErrorPath</key>
  <string>/tmp/hn-daily.err.log</string>
</dict>
</plist>
```

加载任务：`launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.user.hn-daily-report.plist`。

## 3. Agent 调度器 / 聊天渠道投递

### JSON 输出消费

`pipeline.py` 的 stdout 最后一行是结构化 JSON，调度脚本或 Agent 可直接解析：

```json
{"status": "ok", "run_dir": "/Users/alice/hn-daily/2026-12-18-160000", "files": {"data": "...", "html": "...", "markdown": "...", "png": "..."}}
```

### 兼容 `MEDIA:` 投递协议的网关（如 Hermes 等）

传入 `--emit-media-line`，脚本会在 JSON 行之后额外打印一行 `MEDIA:<png_path>`：

```bash
python3 /path/to/scripts/pipeline.py --emit-media-line
```

接入此类网关时的注意事项：
- **调大脚本超时**：CLI 后端跑完 30 篇通常需 10–30 分钟，建议超时至少设为 `1800`–`2700` 秒（使用 OpenAI 兼容 HTTP 后端且并发 4–6 时通常 1–3 分钟即可完成）。
- **媒体目录白名单**：若网关校验 `MEDIA:` 路径权限，需将 `[output].root`（例如 `~/hn-daily`）加入网关允许目录。

### 通过 `post_hook` 推送到任意渠道

在配置中设置 `[archive].post_hook`，即可在每次生成完毕后执行自定义推送或同步（如 Telegram Bot、飞书/企业微信 Webhook、静态站同步等）：

```toml
[archive]
dir = "~/notes/raw/hn-daily"
post_hook = "my-notify-script --image \"$HN_DAILY_PNG\" --html \"$HN_DAILY_HTML\""
```
