# d-skills

面向日常信息获取、翻译与中文写作的 Agent Skills 集合，遵循 [Agent Skills 规范](https://agentskills.io/specification)。

## 技能清单

| 技能 | 说明 | 依赖 |
| --- | --- | --- |
| [hn-daily-report](./skills/hn-daily-report/SKILL.md) | 一条命令生成 Hacker News 中文日报（支持无人值守）：抓取 Top N 原文与完整评论树，调用配置好的 AI 命令或接口生成中文标题、摘要与评论精华，渲染报纸风格 HTML、Markdown 与整页 PNG，并支持单帖深挖 | Python 3.9+、`requirements.txt`、Chromium（截图用） |
| [children-stories](./skills/children-stories/SKILL.md) | 公版/开放授权儿童故事抓取、忠实翻译与分龄朗读改编（胎教、0–3 岁、3–6 岁、6–10 岁、自定义）；附带单源原文摘取与去重台账校验脚本，支持长期建库与单篇即时改编 | Python 3.9+（纯标准库） |
| [technical-article-translation](./skills/technical-article-translation/SKILL.md) | 英文技术文章、博客、官方文档、X Article、X 推文抓取与忠实英译中（输出 `.en.md` + `.zh.md` 双文件结构镜像），并支持长篇学术论文单文件中文深度阐释；附带 X 解析、媒体审计、标点规范与结构/代码块校验脚本 | Python 3.9+（纯标准库）、`curl` |
| [chinese-content-production](./skills/chinese-content-production/SKILL.md) | 非全文结构镜像类的独立中文文章写作、重构与审校：覆盖长文忠实浓缩、原帖与评论区评述，以及将多轮对话或技术/科普资料重构为面向冷读者的独立指南与概念讲解 | 无 |
| [classical-chinese-translation](./skills/classical-chinese-translation/SKILL.md) | 文言文 → 现代中文翻译、审校与改写：以文言原文为事实与语义基准，提供克制忠实（默认）与长篇历史叙事双文体档位，附带反伪翻译与精细搭配校对清单，支持单段即时处理与典籍系列配对文件（`.文.md` / `.白.md`） | 无 |

## 安装与使用

### 1. 使用 `skills` CLI（推荐，跨 Agent 通用）

```bash
# 交互选择并安装到当前项目
npx skills add xsddz/d-skills

# 全局安装全部技能，或仅安装单个技能
npx skills add -g xsddz/d-skills
npx skills add -g xsddz/d-skills --skill hn-daily-report
```

### 2. Claude Code 插件市场

```text
/plugin marketplace add xsddz/d-skills
/plugin install d-skills@d-skills
```

### 3. 手动安装（`git clone`）

克隆仓库后，将需要的 `skills/<skill-name>` 复制或软链（便于 `git pull` 升级）到所用工具的技能目录；支持声明式目录配置的客户端也可直接指向仓库中的 `skills/` 目录：

| 工具 | 全局目录 | 项目目录 |
| --- | --- | --- |
| Claude Code | `~/.claude/skills/` | `.claude/skills/` |
| Codex CLI | `~/.codex/skills/` | `.agents/skills/` |
| Cursor | `~/.cursor/skills/` | `.cursor/skills/` |
| Antigravity | `~/.gemini/config/skills/`（或 `skills.json`） | `.agents/skills/` |
| 其他兼容 Agent | 对应全局目录 | `.agents/skills/` |

> **首次使用**：除 `hn-daily-report` 需按其目录内 `requirements.txt` 安装 Python 依赖外，其余 4 个技能均零第三方依赖。首次触发需要持久化输出目录或 AI 命令时，Agent 会引导在对应技能目录下生成本机 `config.json`（已被 `.gitignore` 忽略）。

## 配置与数据约定

| 类别 | 做法 |
| --- | --- |
| 本机配置 | 首次使用所需的少量本机设置（如数据目录、AI 命令）保存在技能目录下的 `config.json`（不入库，模板见各技能 `assets/config.example.json`），也可通过命令行参数临时覆盖。 |
| 记忆与产物 | 跨会话积累的数据（台账、历史运行快照、生成稿件）保存在技能目录之外的持久目录，升级或重装技能不丢数据。 |
| 单次参数 | 每次运行可能不同的选项（篇数、范围、跳过步骤等）通过命令行参数传入。 |
| 密钥 | 仅通过环境变量提供，配置文件中只记录环境变量名。 |

## 目录结构与校验

每个技能独立存放在 `skills/<skill-name>/` 下：

```text
skills/<skill-name>/
├── SKILL.md        # 必需：触发场景、工作流与约束
├── scripts/        # 可执行脚本：非交互、提供 --help 说明用法与退出码
├── references/     # 按需读取的参考文档
├── assets/         # 模板与配置示例
└── tests/          # 单元测试与契约测试
```

本地验证全部技能规范与测试套件：

```bash
# 校验技能规范（需安装 uv）
for d in skills/*; do uvx --from skills-ref agentskills validate "$d"; done

# 运行带脚本技能的回归与契约测试
python3 -B -m unittest discover -s skills/hn-daily-report/tests -v
python3 -B -m unittest discover -s skills/children-stories/tests -v
python3 -B -m unittest discover -s skills/technical-article-translation/tests -v
```
