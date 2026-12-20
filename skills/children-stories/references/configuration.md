# 初始化与数据位置

本技能涉及三类信息，各放各的地方：

| 类别 | 放在哪 | 内容 |
| --- | --- | --- |
| 初始化配置 | 技能目录下的 `config.json`（首次使用时写入；不入库） | 默认故事库路径 `library_dir` |
| 记忆与数据 | 故事库目录（在技能目录之外，升级技能不会丢） | `library.json`、三层台账、原文 / 译文 / 朗读版 |
| 单次运行参数 | 命令行参数 | `--library-dir`（临时换库）、`--check-files`、`--check-remote` |

故事库路径的取值顺序：`--library-dir` > `config.json` 的 `library_dir`。都没有时，按 SKILL.md「首次使用」询问用户。

## `config.json`

```json
{"library_dir": "~/stories/preschool"}
```

可以由 `init_library.py --remember` 自动写入，也可以手写。同一台机器维护多个库（例如胎教库和睡前故事库）时，`config.json` 记默认那个，其他库用 `--library-dir` 指定。

## `library.json`

属于故事库本身的属性（面向哪个年龄档位、建议字数、文末批注标题），由 `init_library.py` 生成，随故事库目录一起保存和迁移。字段见 [data-contract.md](data-contract.md)。

## 新建故事库

```bash
python3 scripts/init_library.py --library-dir ~/stories/preschool --profile preschool --remember
# 核验至少一个公版来源，写入 ~/stories/preschool/sources.json（格式见 assets/sources.example.json）
python3 scripts/validate_library.py --check-remote
```

`init_library.py` 发现目标目录已有任一台账文件时会直接报错退出，绝不覆盖现有故事库。
