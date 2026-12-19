# 配置分层与查找规则

为避免本机默认路径与内容库本身互相污染，配置拆成**两层**，各司其职：

| 层级 | 文件位置 | 归属与版本管理 | 存放内容 |
| --- | --- | --- | --- |
| **本机/环境配置** | `~/.config/children-stories/config.toml`（遵循 `$XDG_CONFIG_HOME`） | 属于当前机器/用户，**不提交进技能仓库** | 默认故事库路径 `[library].dir` |
| **故事库配置** | `<library-dir>/library.json` | 属于故事库本身，**随故事库 Git 提交** | `name`、`audience_profile`、`target_language`、字数与批注标题 |

这样设计的好处：
- 同一台机器可以同时维护多个不同年龄段的故事库（例如 `~/stories/prenatal` 和 `~/stories/bedtime`），各自通过 `library.json` 声明自己的受众档位，互不干扰。
- 把故事库推到 Git 并在另一台电脑拉下来时，受众档位与三层台账跟着数据走，不会受目标机器环境影响。
- 更新 `d-skills` 仓库不会覆盖你的个人默认路径配置。

## 查找优先级

1. **本机配置文件**：`--config <path>` > 环境变量 `CHILDREN_STORIES_CONFIG` > `$XDG_CONFIG_HOME/children-stories/config.toml`（默认 `~/.config/children-stories/config.toml`）> `<skill 目录>/config.toml`（被 `.gitignore` 忽略）。
2. **故事库目录**：`--library-dir <path>` > 环境变量 `CHILDREN_STORIES_LIBRARY` > 本机配置 `[library].dir`。

## 首次使用：初始化新故事库

```bash
# 1. 创建故事库目录（受众可选：prenatal / toddler / preschool / early-reader）
python3 scripts/init_library.py --library-dir ~/stories/preschool --profile preschool

# 2. 核验至少一个公版来源版本，写入 ~/stories/preschool/sources.json（参考 sources.example.json）

# 3. 可选：将本机默认库路径写入 ~/.config/children-stories/config.toml（参考 config.example.toml）

# 4. 校验状态
python3 scripts/validate_library.py --library-dir ~/stories/preschool --check-remote
```

`init_library.py` 检测到目标目录已有任一正式 JSON 时会直接报错退出，绝不覆盖现有故事库。

## 兼容旧版胎教故事库

如果你已有历史 `prenatal-stories/` 目录（包含 `sources.json`、`manifest.json`、`queue.json` 但没有 `library.json`）：

1. 直接运行 `python3 scripts/validate_library.py --library-dir /path/to/prenatal-stories` 即可校验（兼容旧阻塞状态 `blocked_unsuitable_for_prenatal_adaptation`，仅提示缺少 `library.json`）。
2. 如需显式固化受众档位，只需手工补充一个 `library.json`（设置 `"audience_profile": "prenatal"`），无需改动原有 `sources.json`、`manifest.json`、`queue.json` 或任何 Markdown 文件。
