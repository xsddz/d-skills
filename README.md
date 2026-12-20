# d-skills

通用化、可复用的 Agent Skills 集合。

## 设计边界

- **纯粹的内容与能力生产**：每个技能只负责自身核心任务与本地结构化产物，不耦合特定聊天网关、个人笔记系统、服务器定时部署或线上发布流程。下游如需推送、定时或发布，直接消费技能输出的标准目录与 JSON 即可。
- **彻底通用化**：不包含硬编码本地路径、私有域名、账号或历史项目兼容包袱。
- **可验证**：带脚本的技能附带可独立运行的回归测试与契约测试。

## 目录规范

采用扁平结构，每个技能独立存放在 `skills/<skill-name>/` 下：

```text
d-skills/
└── skills/
    └── <skill-name>/
        ├── SKILL.md            # 技能入口说明（触发场景、步骤、约束）
        ├── scripts/            # 可选：可执行脚本（仅依赖相对路径）
        ├── templates/          # 可选：输出模板
        ├── references/         # 可选：配置、契约、排障与扩展文档
        ├── tests/              # 可选：单元测试与契约回归测试
        └── config.example.toml # 可选：配置示例（不含私钥、个人域名或绝对路径）
```

## 技能清单

| 技能 | 说明 |
| --- | --- |
| [hn-daily-report](./skills/hn-daily-report/SKILL.md) | 抓取 Hacker News Top N 完整原文与评论树，调用可配置 LLM（CLI 或 OpenAI 兼容 API）生成中文日报（报纸风 HTML、Markdown、整页 PNG），保留每次运行的原始数据并支持单帖深挖 |
| [children-stories](./skills/children-stories/SKILL.md) | 公版/开放授权儿童故事甄选、忠实翻译与分龄朗读改编（胎教、0–3 岁、3–6 岁、6–10 岁、自定义）；支持三层台账故事库长期运维与单篇即时改编 |

## 统一配置管理约定

仓库中所有技能遵循同一套三层配置原则，既保证技能仓库本身纯净可升级，又让不同机器和不同数据集互不干扰：

1. **本机/用户配置（不入库）**：统一存放在 `$XDG_CONFIG_HOME/<skill-name>/config.toml`（默认 `~/.config/<skill-name>/config.toml`），由各技能目录中的 `config.example.toml` 复制改写。只放与当前机器/账号相关的选项（如 LLM 后端、本机默认输出或库目录等）。
   - 查找优先级统一为：`CLI 参数` > `环境变量` > `~/.config/<skill-name>/config.toml` > `<skill>/config.toml`（已被 `.gitignore` 忽略）> `内置默认值`。
2. **数据/工作区配置（随数据走）**：对维护长期数据目录的技能（如 `children-stories` 的 `<library-dir>/library.json`），属于「内容本身」的配置（受众档位、目标语言、字数范围等）存放在数据目录内并随数据同步，同一台机器可同时维护多个独立数据目录。
3. **密钥与凭据（不落明文）**：配置文件中只写环境变量名（例如 `api_key_env = "OPENAI_API_KEY"`），实际密钥通过 shell 环境或仅本人可读的独立 env 文件（`chmod 600`）注入，绝不写入 `config.toml` 或提交进 Git。
