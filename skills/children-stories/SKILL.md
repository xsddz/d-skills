---
name: children-stories
description: "公版/开放授权儿童故事甄选、忠实翻译与分龄朗读改编（覆盖胎教、0–3 岁低幼、3–6 岁睡前与 6–10 岁亲子共读）。纯粹聚焦内容生产：支持维护三层台账故事库（来源白名单、候选队列、永久去重台账），也支持单篇即时翻译改编。Use when the user wants to collect, curate, translate, adapt, review, or replace children's / bedtime / prenatal / read-aloud stories (儿童故事、胎教故事、睡前故事、亲子朗读故事、公版童话寓言)."
---

# 儿童故事甄选、忠实译介与朗读改编

将可合法复用的公版或开放授权故事，加工成可追溯、可复核、适合指定年龄段朗读的中文故事。本技能纯粹负责内容生产与故事库质量管理，不涉及网站部署或线上发布；也不是全网爬虫，不把整本书、书架页或搜索结果当成候选文章。

完整内容链：

```text
核验过的来源版本
→ 定位一篇完整故事
→ 版权、完整性与受众适配判断
→ 保存完整来源原文
→ 非中文原文的完整忠实翻译 + 逐段核验
→ 提取 7 项故事不变量 + 二次适配资格判断
→ 按目标受众档位编写忠实朗读版
→ 四方复核与台账归档
```

## 两种使用模式

- **模式 A｜故事库长期运维（默认主力）**：维护一个故事库目录（含 `library.json`、`sources.json`、`queue.json`、`manifest.json`、`raw/`、`adapted/`），它就是本技能的记忆，见下文「记忆与数据」。
- **模式 B｜单篇即时改编（无库）**：用户直接给出某篇公版故事正文、明确公版链接或篇名，并指定年龄档位（未指定时先确认或说明采用的档位）——可不建三层台账，但**同样必须完整执行**「版权核查 → 完整忠实译文 → 提取 7 项故事不变量 → 适配资格判断 → 忠实朗读版 → 四方复核」。默认在回复中交付忠实朗读版及简要来源与版权说明；忠实译文与 7 项不变量用于内部复核，或按用户需要一并输出/写入指定文件。

## 不可偏移的原则

1. **来源先于故事。** 只使用具体、可核验的公版或允许衍生的开放授权版本；作品公版不代表某个现代译本公版。
2. **只从来源白名单逐篇发现。** 不扫描宽泛书架，不把整本书当候选，不预灌大量标题，不从普通故事站、自媒体或搜索结果搬运。
3. **故事级不可变去重。** 每篇用 `story_key = <source_id>::<来源内规范化篇名或稳定标识>` 标识；已入 `manifest.json` 或 `queue.json` 的故事不再发现、判断或采集。
4. **一篇一篇串行。** 同一篇依次完成原文、译文、核验、不变量、适配和复核；不要拆给多个 agent，也不要用脚本批量抓取、切分或翻译正文。
5. **翻译与适配分离。** 译文稿必须完整忠实、不提前柔化；改编稿以已核验译文为底稿并回看原文。
6. **忠实高于温柔。** 只调整讲述节奏、句长与口语画面，不能改变角色选择、关键事件、顺序、因果、结局、寓意或原作气质。
7. **不适合就拒绝。** 无法既保留原意又适合目标受众朗读时，记录阻塞原因并停止，不能“洗白”或另写温柔故事冒充改编。
8. **所有判断都留痕。** 已处理、版权不清和不适合的故事都永久保留在 `manifest.json`，避免重复劳动。
9. **失败时保护数据（fail-closed）。** JSON 损坏、结构不合法、来源不可达或授权不清时立刻停止；不得改名、删除、清空或重建正式数据来“修复”。
10. **只有明确重置才从头开始。** 普通“继续采集”永远保留历史台账。

## 首次使用：初始化

模式 A 需要知道故事库在哪里。检查技能目录下的 `config.json`（形如 `{"library_dir": "..."}`）：

- **有** → 直接使用其中的 `library_dir`。
- **没有，且用户未给出库路径** → 问用户：已有故事库在哪，还是新建？新建的话放哪、面向哪个年龄档位（见 [references/audience-profiles.md](references/audience-profiles.md)）。
  - 新建：`python3 scripts/init_library.py --library-dir <dir> --profile <prenatal|toddler|preschool|early-reader|custom> --remember`（`--remember` 会把路径写入 `config.json`），然后核验至少一个公版来源写入 `sources.json`（格式见 `assets/sources.example.json`）。
  - 已有：把 `{"library_dir": "<dir>"}` 写入 `config.json`。

单次调用也可以用 `--library-dir` 临时指定别的库。模式 B 不需要初始化。

## 记忆与数据

故事库目录就是本技能跨会话的记忆，放在技能目录之外，升级技能不会丢：

```text
<library_dir>/
├── library.json        # 这个库面向的年龄档位、字数建议
├── sources.json        # 已核验的来源版本（只存版本，不塞单篇故事）
├── manifest.json       # 所有判断过的故事（含阻塞项）的永久台账
├── queue.json          # 待处理的单篇候选
├── raw/<slug>.<lang>.md   # 来源原文；非中文来源另有 <slug>.zh.md 忠实译文
└── adapted/<slug>.zh.md   # 朗读改编版
```

每次开工先读这份记忆（下文「固定开场」），靠 `manifest.json` 和 `queue.json` 避免重复判断同一篇故事，并接着上次中断的进度继续。字段契约见 [references/data-contract.md](references/data-contract.md)。

## 模式 A 固定开场（每次故事库调用必做）

优化或测试技能本身时不运行采集；用户要求检查、继续、采集、处理或替换故事库内容时执行：

### 1. 只读校验正式状态

```bash
python3 scripts/validate_library.py --check-files --check-remote
```

（未完成初始化或临时换库时加 `--library-dir <dir>`。）

该脚本：
- 读取并验证 `library.json`、`sources.json`、`manifest.json`、`queue.json`
- 检查未知来源、重复 `story_key`、已处理故事仍在队列、缺失正文文件与来源端点可达性
- 仅在标准输出返回摘要、`in_progress_stories`、`next_candidate`、`next_source_to_inspect`、来源统计、警告和错误；**不写入任何项目文件，不另存派生预览**
- 绝不扫描书架、内置种子故事或修改正式 JSON

脚本非零退出时先报告错误并停止任何内容写入；绝不用空数据覆盖正式文件。

### 2. 来源巡检与总配额边界

1. 确定本次**处理总配额**：用户未指定时为 1 篇，指定 N 篇时为 N 篇。
2. **断点续跑优先**：若 `in_progress_stories` 非空（上次中途中断的 `raw_collected` / `translated_draft` / `adapted_draft` 等），先将其顺序收尾至 `adaptation_verified`，再消费 `queue.json`；既有未完成项与 `queue.json` 候选按优先级共同占用本次处理配额，逐篇串行处理。
3. 同时读取脚本输出的 `next_source_to_inspect`，打开该来源具体正文，完成至少一篇未处理新故事检查。**这是来源维护动作，不自动增加处理配额。**
4. 在目录或正文中定位一篇边界清晰、完整独立的故事，生成 `story_key` 并对照 `manifest.json` 与 `queue.json`；已存在则找下一篇。
5. 阅读全文后再判断，不凭标题关键词判断：
   - 版权不清、文本不完整或明显不适合目标受众 → 直接写入 `manifest.json` 阻塞项，不入 queue，也**不计入成功处理配额**。
   - 初步合格且配额尚有缺口 → 加入 `queue.json` 后顺序处理补足缺口。
   - 初步合格但既有候选已占满配额 → **只加入 `queue.json`，留待下次处理**，不得为了自动检查把 N 篇变成 N+1 篇。
6. 只有完整走到 `adaptation_verified` 或 `reviewed` 的故事才计入成功处理数量；不足时如实说明，不凑数。

## 符合性判断（先判断，后采集）

1. **版权资格**：当前具体版本有明确 Public Domain / no known restrictions，或允许衍生的开放协议（CC BY / CC BY-SA 保留署名与相同方式共享要求）；记录具体证据 URL、作者、译者与版本。现代中文译本默认不可复用。版权不清记 `blocked_license_unclear`，不保存原文。
2. **完整性资格**：必须是完整独立故事或可独立成篇的完整章节；不采目录、简介、节选、跨章截断或残缺结局。不完整记 `blocked_incomplete_source_text`。
3. **受众适配资格**：按库配置（或用户指定）的 `audience_profile` 判断能否在保留全部故事不变量的前提下完成朗读适配，细则见 [references/audience-profiles.md](references/audience-profiles.md)。若核心意义依赖与该档位冲突的血腥、恐吓、羞辱或残酷惩罚，且弱化就会改变故事本体，记 `blocked_unsuitable_for_audience`（注明目标档位与原因）。

来源白名单优先级：Project Gutenberg 具体版本 → Wikisource / 维基文库具体版本 → Internet Archive 明确公版版本 → 允许衍生的 CC 来源 → 明确可复用的中国古籍原文。默认禁止普通故事站、公众号、自媒体、UGC、音频课平台、现代绘本、出版社电子书及只写「来源网络/如侵删」的页面。

## 单篇串行处理（8 步）

1. **锁定来源**：复核版本与授权证据；将候选**同步从 `queue.json` 移除并写入 `manifest.json`**（不得同时留在两处），状态置为 `license_verified`。
2. **保存完整原文**：写入 `raw/<slug>.<source-lang>.md`，保持原文标题、段落、对话与结构不变；frontmatter 字段与真实 UTC 时间戳格式见 [references/data-contract.md](references/data-contract.md)。
3. **完整忠实翻译**：非中文原文在同一上下文逐段译至 `raw/<slug>.zh.md`（不提前柔化、不删冲突、不改结局、不补寓意），逐段对照原文排除漏译、错译、增译与意义漂移后，再将 `translation_status` 从 `draft` 改为 `verified`。中文原文不复制第二份译文，记录 `translation_status: not_applicable_same_language`。
4. **提取 7 项故事不变量**：记录 `protagonists`、`central_conflict`、`key_events`、`causal_chain`、`ending`、`meaning`、`original_tone`（库模式写入 `manifest.json`，不塞进正文）。
5. **二次适配资格判断**：确认 7 项不变量能否在目标受众档位中全部保留；不能则记 `blocked_unsuitable_for_audience` 停止，可以则推进为 `adaptation_eligible`。
6. **编写忠实朗读版**：按 [references/audience-profiles.md](references/audience-profiles.md) 的对应档位字数、语速与措辞标准写入 `adapted/<slug>.zh.md`。正文只讲故事，不写导读或直白说教；朗读提示或延伸提问仅放文末小批注区（1–3 句），不替代正文、不改写原作寓意。
7. **四方复核**：同时对照（1）来源原文、（2）忠实译文、（3）7 项故事不变量、（4）朗读适配稿，逐项核验无漂移；不可只读适配稿自审。通过后状态推进为 `adaptation_verified`（未经用户确认不标 `reviewed`）。
8. **收尾校验与读回**：库模式下更新 `manifest.json` 最终状态与相对路径，再跑 `scripts/validate_library.py --library-dir <dir> --check-files` 确认全部一致，并读回内容文件与台账记录。

## 替换故事与重置语义

### 替换已完成的故事

用户明确拒绝某篇已完成故事并要求换一篇时，按单闭环处理，不重置整个故事库：

1. 在 `manifest.json` 中保留旧故事的 `story_key`、来源定位与版权信息，将状态改为对应 `blocked_*` 并记录原因与判断时间；**不得删除该台账记录**，避免以后重复发现或放回队列。
2. 删除旧故事在 `raw/`、`adapted/` 下的正文文件，同时移除 `manifest.json` 中失效的文件路径字段。
3. 串行发现并处理等量（1 篇）替代故事至 `adaptation_verified`（只补足撤下数量，不借机扩大配额）。
4. 运行 `scripts/validate_library.py --library-dir <dir> --check-files`，确认有效故事总数与替换前一致，且旧 `story_key` 仅留在 `manifest.json` 阻塞台账中。

### 重置语义

仅在用户明确要求「重置故事库 / 清空记录从头采集」时执行，默认保留 `sources.json` 与 `library.json`，清空 `manifest.json`、`queue.json` 及 `raw/`、`adapted/` 中由本流程生成的文件。执行前必须列出受影响范围并等待确认；不要创建 `.bak`、`.invalid` 或平行目录，如需回溯请依靠外部版本控制或备份。

## 踩坑提醒（Gotchas）

- **作品公版 ≠ 译本公版**：伊索寓言、格林童话等作品本身公版，但现代英译本、中译本可能仍有版权。只用来源页面明确声明公版或开放授权的具体版本。
- **电子书编号对应的版本要核对文件头**：Project Gutenberg 同一作品常有多个译本，编号与译者容易记混（如 #21 是 George Fyler Townsend 译本）。以正文文件头的 Title / Translator 为准。
- **故事边界**：合集正文里篇与篇之间可能没有明显分隔，寓言末尾常带一句寓意；确认完整开头与结尾后再保存，寓意句属于原文内容，不要删掉。
- **「温和化」的尺度**：可以把「被狼撕碎」改成「被狼吃掉了」这样降低措辞刺激，但不能把「被吃掉」改成「跑掉了」——后者改变了结局，应该记阻塞。
- **状态只在一处**：同一篇不能同时出现在 `queue.json` 和 `manifest.json`；移入台账时两个文件一起改，改完跑校验。

## 工具纪律

- 故事正文必须由 agent 人工逐篇读取、翻译、对照和改写；禁止用临时脚本批量抓取、切分、翻译或拼接正文。
- 状态校验和初始化使用固定的 `scripts/validate_library.py` / `scripts/init_library.py`；不要用内联 Python 替代正式脚本。
- 不确定时停止并说明，不编造来源、授权、正文或校验结果。

## 参考文档

- [references/audience-profiles.md](references/audience-profiles.md)：初始化选档位、判断适配资格或编写朗读版时
- [references/data-contract.md](references/data-contract.md)：写入台账、队列或文件 frontmatter 时
- [references/configuration.md](references/configuration.md)：初始化或切换故事库时
