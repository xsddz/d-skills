# 初始化与数据位置

三类信息各放各的地方：

| 类别 | 放在哪 | 内容 |
| --- | --- | --- |
| 初始化配置 | 技能目录下的 `config.json`（模板见 `assets/config.example.json`；不入库） | 默认故事库路径 `library_dir` |
| 记忆与数据 | 故事库目录（在技能目录之外，升级技能不会丢） | `library.json`、`sources.json`、`stories.json`、`raw/`、`adapted/` |
| 单次运行参数 | 命令行参数 | `--library-dir`（临时换库）、`--check-files`、`--check-remote`、`--source` / `--url` |

故事库路径优先级：`--library-dir` > `config.json` 的 `library_dir`。都没有时，模式 A 按 SKILL.md「首次使用」询问用户；模式 B（单篇直接改编）不需要配置。

## `config.json`

```json
{
  "library_dir": "~/stories/preschool"
}
```

可由 `init_library.py --remember` 自动写入，也可以手写。同一台机器维护多个库（如胎教库与睡前故事库）时，`config.json` 记默认那个，其他库用 `--library-dir` 指定。

## 新建故事库

```bash
python3 scripts/init_library.py --library-dir ~/stories/preschool --profile preschool --remember
# 核验至少一个公版来源写入 ~/stories/preschool/sources.json（格式见 assets/sources.example.json）
python3 scripts/validate_library.py --check-files --check-remote
```

`init_library.py` 发现目标目录已有任一正式状态文件（`library.json`、`sources.json`、`stories.json`）时会报错退出，绝不覆盖现有故事库。
