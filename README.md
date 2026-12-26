# d-skills

通用化、可复用的 Agent Skills 集合，遵循 [Agent Skills 规范](https://agentskills.io/specification)。

## 设计边界

- **纯粹的技能**：只负责自身任务与本地产物，不耦合聊天网关、笔记同步、定时部署或线上发布。下游需要推送或定时，消费技能输出的目录与 JSON 即可。
- **彻底通用化**：不包含私有路径、域名、账号或历史项目包袱。
- **可验证**：带脚本的技能附带回归测试与契约测试。

## 目录规范

每个技能独立存放在 `skills/<skill-name>/` 下：

```text
skills/<skill-name>/
├── SKILL.md        # 必需：触发场景、首次使用、步骤、踩坑提醒
├── scripts/        # 可执行脚本：非交互、--help 写清用法与退出码、结果走 stdout、进度走 stderr
├── references/     # 按需读取的文档（SKILL.md 中写明何时读取）
├── assets/         # 模板、配置模板、示例数据
└── tests/          # 回归测试与契约测试
```

## 配置、记忆与产物

参照 Anthropic《构建 Claude Code 的经验：我们如何使用 Skill》中的「初始化流程」与「记忆与数据存储」：

| 类别 | 做法 |
| --- | --- |
| 初始化配置 | 技能使用前需要用户提供的少量信息（如数据放哪、用哪个 AI 命令）存放在技能目录下的 `config.json`（已被 `.gitignore` 忽略）。不存在时由 Agent 在首次使用时询问用户并写入，也可以通过命令行参数临时指定；模板放在 `assets/`。 |
| 记忆与数据 | 技能跨会话积累的数据（台账、历史运行、日志）放在技能目录之外的持久目录（由 `config.json` 指定），升级或重装技能不会丢失；有状态的技能（如故事库）可按需读取历史记录避免重复。 |
| 单次运行参数 | 每次可能不同的选择（数量、范围、跳过某步）用命令行参数传入。 |
| 密钥 | 只通过环境变量提供，配置文件里只写变量名。 |

## 技能清单

| 技能 | 说明 |
| --- | --- |
| [hn-daily-report](./skills/hn-daily-report/SKILL.md) | 一条命令生成 Hacker News 中文日报（可无人值守）：抓取 Top N 完整原文与评论树，调用配置好的 AI 命令生成中文标题、摘要与评论精华，渲染报纸风格 HTML、Markdown 与整页 PNG；保存每期原始数据，并支持单帖深挖 |
| [children-stories](./skills/children-stories/SKILL.md) | 公版/开放授权儿童故事抓取、忠实翻译与分龄朗读改编（胎教、0–3 岁、3–6 岁、6–10 岁、自定义）；提供单源原文摘取与去重台账校验脚本（纯标准库），支持长期建库与单篇即时改编 |
| [technical-article-translation](./skills/technical-article-translation/SKILL.md) | 英文技术文章、博客、官方文档、X Article、X 推文抓取与忠实英译中（输出 `.en.md` + `.zh.md` 双文件结构镜像），并支持长篇学术论文单文件中文深度阐释；附带 X 解析、媒体审计、标点规范与结构/代码块校验脚本（纯标准库） |
| [chinese-content-production](./skills/chinese-content-production/SKILL.md) | 非全文结构镜像类的独立中文文章写作、重构与审校：覆盖长文忠实浓缩、原帖+评论区评述，以及将多轮对话或技术/科普资料重构为面向冷读者的独立指南与概念讲解 |
| [classical-chinese-translation](./skills/classical-chinese-translation/SKILL.md) | 文言文 → 现代中文忠实翻译、逐段审校与改写：以文言原文为事实与语义基准，通过段落台账守住纪年、主语、因果与话语归属，支持单段即时处理与典籍系列配对文件（`.文.md` / `.白.md`） |
