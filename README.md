# d-skills

通用化、可复用的 Agent Skills 集合。

## 目录规范

采用扁平结构，每个技能独立存放在 `skills/<skill-name>/` 下：

```text
d-skills/
└── skills/
    └── <skill-name>/
        ├── SKILL.md            # 技能入口说明（触发场景、步骤、约束）
        ├── scripts/            # 可选：可执行脚本（仅依赖相对路径，不硬编码个人目录）
        ├── templates/          # 可选：输出模板
        ├── references/         # 可选：配置、契约、排障与扩展文档
        └── config.example.toml # 可选：配置示例（不包含私钥、个人域名或绝对路径）
```

## 技能清单

| 技能 | 说明 |
| --- | --- |
| [hn-daily-report](./skills/hn-daily-report/SKILL.md) | 抓取 Hacker News Top N 完整原文与评论树，调用可配置 LLM（CLI 或 OpenAI 兼容 API）生成中文日报（报纸风 HTML、Markdown、整页 PNG），保留每次运行的原始数据并支持单帖深挖 |
