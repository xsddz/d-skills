# 配置分层与查找规则

为避免本机默认路径与内容库本身互相污染，配置拆成**两层**，各司其职：

| 层级 | 文件位置 | 归属与管理 | 存放内容 |
| --- | --- | --- | --- |
| **本机/环境配置** | `$XDG_CONFIG_HOME/children-stories/config.toml`（默认 `~/.config/children-stories/config.toml`） | 属于当前机器/用户，**不提交进技能仓库** | 默认故事库路径 `[library].dir` |
| **故事库配置** | `<library-dir>/library.json` | 属于故事库本身，随故事库目录保存与同步 | `name`、`audience_profile`、`target_language`、字数与批注标题 |

这样设计的好处：
- 同一台机器可以同时维护多个不同年龄段的故事库（例如 `~/stories/prenatal` 和 `~/stories/bedtime`），各自通过 `library.json` 声明自己的受众档位，互不干扰。
- 将故事库目录复制到另一台电脑时，受众档位与三层台账跟着数据走，不会受目标机器环境影响。
- 更新 `d-skills` 仓库不会覆盖你的个人默认路径配置。

## 查找优先级

1. **本机配置文件**：`--config <path>` > 环境变量 `CHILDREN_STORIES_CONFIG` > `$XDG_CONFIG_HOME/children-stories/config.toml`（默认 `~/.config/children-stories/config.toml`）> `<skill 目录>/config.toml`（被 `.gitignore` 忽略）。
2. **故事库目录**：`--library-dir <path>` > 环境变量 `CHILDREN_STORIES_LIBRARY` > 本机配置 `[library].dir`。

## 首次使用：初始化新故事库

```bash
# 1. 创建故事库目录（受众可选：prenatal / toddler / preschool / early-reader / custom）
python3 scripts/init_library.py --library-dir ~/stories/preschool --profile preschool

# 2. 核验至少一个公版来源版本，写入 ~/stories/preschool/sources.json（参考 sources.example.json）

# 3. 可选：将本机默认库路径写入 ~/.config/children-stories/config.toml（参考 config.example.toml）

# 4. 校验状态
python3 scripts/validate_library.py --library-dir ~/stories/preschool --check-remote
```

`init_library.py` 检测到目标目录已有任一正式 JSON 时会直接报错退出，绝不覆盖现有故事库。
