---
name: children-stories
description: "抓取公版或开放授权故事原文，完成忠实中文翻译，再按年龄档位（胎教、0–3 岁低幼、3–6 岁睡前、6–10 岁共读）改编成适合讲给儿童听的中文朗读版；支持维护带去重台账的故事库，也支持单篇即时翻译改编。Use when the user wants to fetch, translate, adapt, collect, or replace public-domain children's / bedtime / prenatal / read-aloud stories (儿童故事、胎教故事、睡前故事、亲子朗读故事、公版童话寓言)."
compatibility: Requires Python 3.9+ (stdlib only) and network access when fetching remote public-domain sources.
---

# 公版儿童故事抓取、翻译与朗读改编

把明确公版或开放授权的故事，一步步加工成可追溯、适合讲给指定年龄段孩子听的中文故事：

```text
挑一篇未做过的公版故事 → 抓并保存完整原文 → 忠实中文翻译 → 按年龄档位朗读改编 → 核对归档
```

本技能纯粹负责内容生产与本地归档，不涉及网站部署或线上发布；脚本全部基于 Python 标准库，无需安装额外依赖。

## 两种使用模式

- **模式 A｜故事库持续积累（默认）**：维护一个外部故事库目录（来源清单、去重台账、原文、译文、朗读版），每次说“再做 N 篇”就接着往里攒，不会重复挑已做或已跳过的篇目。
- **模式 B｜单篇直接改编（无库）**：用户直接给一篇公版正文、公版链接或明确篇名，并指定年龄档位（未指定时先确认）——不用建库，但同样走完「版权核查 → 原文读取 → 忠实翻译 → 分龄朗读改编 → 对照自检」。默认在回复中给出朗读版和简要来源版权说明；如需落盘或一并输出忠实译文，按用户要求处理。

## 首次使用：初始化（仅模式 A）

检查技能目录下是否有 `config.json`（模板见 `assets/config.example.json`）：

- **有** → 直接使用其中的 `library_dir`。
- **没有，且用户未指定库目录** → 先问用户两件事：已有故事库在哪，还是新建？新建的话放哪个目录、面向哪个年龄档位（见 [references/audience-profiles.md](references/audience-profiles.md)）。
  - 新建：`python3 scripts/init_library.py --library-dir <dir> --profile <prenatal|toddler|preschool|early-reader|custom> --remember`，再核验至少一个公版来源写入 `<dir>/sources.json`（格式见 `assets/sources.example.json`）。
  - 已有：把 `{"library_dir": "<dir>"}` 写入 `config.json`。

单次调用可用 `--library-dir <dir>` 临时换库。模式 B 不需要初始化。

## 记忆与数据

故事库目录放在技能目录之外，升级或重装技能不会丢数据：

```text
<library_dir>/
├── library.json            # 年龄档位、建议字数、文末批注标题
├── sources.json            # 已核验的公版/开放授权来源清单（版本级）
├── stories.json            # 唯一去重台账（done / in_progress / skipped）
├── .cache/                 # fetch_source.py 下载缓存的整本来源文本（可删可重建）
├── raw/<slug>.<lang>.md    # 完整来源原文；非中文原文另有 <slug>.zh.md 忠实译文
└── adapted/<slug>.zh.md    # 适合指定年龄段朗读的中文改编版
```

字段规范见 [references/data-contract.md](references/data-contract.md)。

## 5 条底线

1. **版权先于采集**：只用具体、可核验的公版或允许衍生的开放授权版本（Project Gutenberg、Wikisource/维基文库、Internet Archive 明确公版、允许衍生的 CC 来源、古籍原文）。**作品公版不等于现代译本公版**；不用普通故事站、公众号、自媒体或“来源网络”。版权不清直接记 `skipped`，不存原文。
2. **逐篇精做，不批量切书硬翻**：用 `fetch_source.py` 查目录、读单篇、精确摘取单篇原文；翻译与改编由 Agent 一篇一篇认真完成，不写脚本把整本书批量切分或机翻。
3. **翻译与改编分离**：非中文原文先写完整忠实译文（不提前柔化、不删冲突、不改结局），再基于译文并回看原文写朗读改编版；中文原文跳过译文步骤。
4. **忠实高于温柔**：改编只调句长、语速、口语节奏、画面细节与刺激性措辞烈度，**不改主角选择、核心冲突、关键事件顺序、因果结局与原作寓意**。保留原意就一定不适龄的篇目，直接记 `skipped` 放弃，不“洗白”魔改。
5. **失败保护数据（fail-closed）**：JSON 损坏、台账冲突或校验报错时立刻停下报告，绝不删改、清空或重建正式文件来“修复”。

## 模式 A 工作流（做 N 篇故事，默认 N = 1）

### 1. 检查当前库状态

```bash
python3 scripts/validate_library.py --check-files
```

需要同时核查来源链接可达性时加 `--check-remote`。脚本只读不改文件，会输出当前年龄档位、已做/跳过统计、`in_progress_stories` 和记录最少的 `next_source_to_inspect`。

- 若 `in_progress_stories` 非空，优先把中断的那篇收尾到 `done`。

### 2. 挑一篇未做过的公版故事并读全文

借助 `scripts/fetch_source.py` 定位并通读全文（支持 `--source <id>` 读库中来源，或模式 B 用 `--url <url>`）：

```bash
python3 scripts/fetch_source.py head --source gutenberg-21 --lines 120
python3 scripts/fetch_source.py search --source gutenberg-21 --query "Crow and the Pitcher"
python3 scripts/fetch_source.py read --source gutenberg-21 --start 1200 --end 1260 --numbers
```

1. 核对文件头的标题、作者、译者与公版声明，确认与 `sources.json` 一致。
2. 按 `<source_id>::<规范化篇名>` 构造 `story_key`，对照 `stories.json` 跳过已记录的篇目。
3. 通读整篇正文，判断三件事：**版权明确**、**篇幅完整独立（非节选/残缺）**、**适合当前年龄档位**。
   - 不合格 → 直接在 `stories.json` 记为 `status: "skipped"`（填 `skip_reason` 和 `reason`），不留正文文件，继续挑下一篇，不计入本次 N 篇。

### 3. 精确保存完整原文

确认起止行号后，用脚本原文摘取落盘（自动填来源与版权 frontmatter，避免手抄漏段）：

```bash
python3 scripts/fetch_source.py extract \
  --source gutenberg-21 --start 1205 --end 1252 \
  --title "The Crow and the Pitcher" \
  --locator "The Crow and the Pitcher" \
  --story-key "gutenberg-21::the-crow-and-the-pitcher" \
  --output "<library_dir>/raw/crow-and-pitcher.en.md"
```

### 4. 完整忠实翻译（非中文原文）

逐段将原文译至 `raw/<slug>.zh.md`，保持情节、对话、语气与末尾寓意完整；译完逐段对照原文排查漏译、错译、增译。中文原文直接跳过此步。

### 5. 分龄朗读改编与对照自检

按 [references/audience-profiles.md](references/audience-profiles.md) 对应档位的字数、语感与文末批注要求，写出 `adapted/<slug>.zh.md`：
- 正文只讲故事，不写导读或生硬说教；朗读提示或 1–2 个共读提问放文末小批注区（1–3 句）。
- 写完同时对照**原文**与**忠实译文**做 5 项自检：① 主角选择未变、② 核心冲突未删、③ 关键事件顺序未乱、④ 因果与结局未改、⑤ 原作寓意与气质未歪。若发现无法兼顾适龄与忠实，删掉已写文件并改记 `skipped`。
- 通过后在 `stories.json` 记为 `status: "done"`，运行收尾校验确认全部一致：

```bash
python3 scripts/validate_library.py --check-files
```

## 替换某篇已完成故事

用户要求撤下某篇已做好的故事并换一篇时：
1. 在 `stories.json` 中保留它的 `story_key`，把 `status` 改为 `skipped`（写明 `skip_reason` 与 `reason`），**删除**其 `raw_path` / `translation_path` / `adapted_path` 字段（不删台账记录，防止以后重复挑到）。
2. 删除磁盘上对应的 `raw/`、`adapted/` 文件。
3. 按正常流程补做 1 篇新故事，再跑 `python3 scripts/validate_library.py --check-files`。

## 踩坑提醒（Gotchas）

- **核对文件头再信编号**：Project Gutenberg 同一经典常有多个译本（如 #21 是 George Fyler Townsend 译本），一定先用 `fetch_source.py head` 看正文文件头，不凭记忆写译者。
- **寓言末尾的寓意句属于原文**：`extract` 定结束行号时把原带寓意句一并包含进去，不要截丢。
- **「温和化」有边界**：可以把“被狼撕成碎片”改为“被狼吃掉了”，但不能把“被吃掉”改成“逃跑了”——后者改了结局，应记 `skipped`。
- **跳过项不留脏文件**：标成 `skipped` 的篇目必须删掉磁盘正文并清掉路径字段，否则 `validate_library.py --check-files` 会报错。
- **改动前先确认**：修改 `config.json`、清空或重置正式台账前，先列出影响范围并经用户确认。

## 参考文档（按需读取）

- [references/audience-profiles.md](references/audience-profiles.md)：初始化选档位、判断适龄性或写朗读版时
- [references/data-contract.md](references/data-contract.md)：读写 `library.json`、`sources.json`、`stories.json` 或 frontmatter 时
- [references/configuration.md](references/configuration.md)：初始化或切换故事库时
