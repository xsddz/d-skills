---
name: technical-article-translation
description: "抓取英文技术文章、博客、官方文档、X Article、X 推文或学术论文，先生成与来源原文及渲染效果一致的英文基准稿（.en.md），再严格基于该英文基准译出结构 1:1 镜像、自然忠实的中文译稿（.zh.md），并对长篇学术论文支持单文件中文深度阐释；附带 X Article 解析、X 媒体审计、标点规范化与结构/代码块校验脚本。Use when the user asks to translate, review, or rewrite an English technical article, blog post, docs page, X/Twitter post, X Article, or arXiv paper into Chinese Markdown (翻译技术文章、英文博客、X 文章、论文解读、审校译文)."
compatibility: Requires Python 3.9+ (stdlib only), curl for fetching remote pages/FxTwitter JSON, and optional ffprobe when verifying X GIF/video media.
---

# 技术文章翻译（英译中）

将英文技术内容（博客、文档页、X Article、X 推文、本地 Markdown 或论文）加工为结构保真、读感自然的中文 Markdown。本技能纯粹负责内容抓取、翻译与本地校验，不耦合外部发布或同步工具；所有脚本均基于 Python 标准库，无需安装第三方包。

## 核心原则：先确立英文基准，再严格译自英文

1. **英文原稿必须与抓取的原文内容及渲染效果一致**：
   - `.en.md` 不是“大致抽出来的草稿”，而是与原页面内容、结构、排版效果一致的**来源基准稿**（标题层级、段落与 hard break、真列表 vs 字面 `- ` 行、代码块内容与语言、图片/视频/内嵌推文顺序与链接、公式均须还原准确）。
   - X Article 必须由 `parse_x_article.py --emit-en` 生成并通过 `--check`；博客/文档页必须通读 `.en.md` 并核对源站结构（含高亮代码块时用 `verify_source_code_blocks.py` 做三方校验）。
   - 若发现解析器或抽取逻辑本身破坏了渲染效果（如漏转义 `<tag>`、吞进强调空格、拆分代码 token、粘连卡片文本、泄漏占位符/框架标记），先修抽取/解析源头并重建 `.en.md`，**不要手工 patch 单篇英文正文**；原文自带的作者笔误或平台数据瑕疵则保持 `.en.md` 不动。
2. **中文稿严格基于校验通过的 `.en.md` 翻译**：
   - 先完成并确认 `.en.md` 成立，再开始翻译 `.zh.md`；结构与渲染效果 1:1 镜像 `.en.md`。
   - 重写或整篇重译时，`.en.md` 是**唯一内容来源**，不以旧 `.zh.md` 或审校清单为骨架；若 `.en.md` 因解析修复而重建，`.zh.md` 必须依据新版 `.en.md` 同步更新。

## 交付形态

| 来源 / 需求 | 产出文件 | 说明 |
| --- | --- | --- |
| 普通英文文章、博客、文档、X Article、X 推文 | `<slug>.en.md` + `<slug>.zh.md` | 英文基准稿与中文译稿分开存放，结构 1:1 镜像（不做单文件混排） |
| 中文原文的 X Article / X 推文 | 仅 `<slug>.zh.md` | 保留原文归档（`review_status: "source-checked"`），不重翻、不造英文副本 |
| 学术论文（arXiv / 会议长论文） | 仅 `<slug>.zh.md` | 默认走中文深度阐释路线，先读 [references/academic-paper.md](references/academic-paper.md)；用户明确要全文翻译时才走双文件 |

## 首次使用：初始化（可选）

检查技能目录下是否有 `config.json`（模板见 `assets/config.example.json`，形如 `{"output_dir": "~/translations"}`）：

- **有，且用户未另指定路径** → 输出到其中的 `output_dir`。
- **没有，且用户未指定目录** → 询问用户希望默认存到哪里并写入 `config.json`（或按用户要求直接写入当前目录）。
- **已有同名 `<slug>` 文件** → 先读现有 frontmatter 的 `source_url`：同一来源优先做恢复式复核，来源不同则起更具体的 slug，不盲目覆盖。

## 核心工作流（单篇串行到底）

多篇文章严格一篇做完再开下一篇；**单篇文章必须由同一个上下文一气呵成**，禁止拆给多个子 Agent 分段翻译，也禁止写临时脚本拼接、改写或代替人工审校正文。

### 1. 抓取并验收英文基准稿（`.en.md`）

抓取细节、媒体模板与特殊站点避坑见 [references/source-fetching.md](references/source-fetching.md)：

- **X / Twitter URL**：先请求 FxTwitter JSON 判断 `tweet.article` 是否存在，不凭链接猜：
  - **X Article**：`parse_x_article.py <json> --audit`（有 warning 立刻停）→ `--emit-en` 写 `<slug>.en.md` → `--check <slug>.en.md` 验证逐字节一致 → 通读 `.en.md` 确认渲染效果与语义无截断。
  - **普通 X 推文**：`inspect_x_post_media.py <json> --audit`（含媒体再跑 `--check-media`）提取正文与原始/最高画质媒体，按 `media.all` 顺序生成 `.en.md`。
- **博客 / 文档页**：优先 Jina（`curl -fsSL "https://r.jina.ai/<url>"`）并清理导航/订阅等页面 chrome；Jina 失败、403、破坏代码块或疑似截断时，直接抓取源站 HTML 抽取正文并通读核对首尾、标题、图片与代码块。
- **学术论文**：按 [references/academic-paper.md](references/academic-paper.md) 优先获取 arXiv source / LaTeX 或 ar5iv HTML。

### 2. 写入标准 YAML Frontmatter

字符串值一律加双引号，避免冒号导致 YAML 解析失败：

```yaml
---
title: "..."
author: "..."
source_url: "..."
published_at: "..."
fetched_at: "YYYY-MM-DDTHH:MM:SSZ"
updated_at: "YYYY-MM-DDTHH:MM:SSZ"
language: "en"
review_status: "source-checked"
---
```

- `published_at` 填原文真实发布日期（不把 Jina 抓取时间当发布日期）；`fetched_at` / `updated_at` 须取实际执行后的真实 UTC 时间（如 `date -u +%Y-%m-%dT%H:%M:%SZ`），不估写。
- 英文基准稿标 `review_status: "source-checked"`；中文初稿标 `draft`，未经用户确认不改 `reviewed`。

### 3. 基于 `.en.md` 逐段忠实翻译

先读 [references/translation-rules.md](references/translation-rules.md) 定基调，再按自然段逐段译至 `<slug>.zh.md`：

- **必须原样保留**：标题层级、列表、引用、表格、分隔线、hard break（行尾双空格）、图片/视频位置与 URL、代码围栏（language 与代码逐字节一致）、行内代码（内容与顺序一致）、外部嵌入 `<figure class="external-embed" ...>` 协议标识（仅可译回退链接显示文字）。
- **Prompt / 配置块分两类处理**：
  - 含代码、路径、配置项、变量占位符，或原文明确要求原样复制执行的英文技术 prompt / 模板 → **逐字保留原文不译**，只译前后说明；
  - 面向普通读者的纯自然语言提示词（无代码、路径或变量语法）→ **译成自然、可直接使用的中文**。
- **必须翻译**：正文、标题、图注、非代码教学标签；代码块外用于演示语言现象的英文例句保留原例并附中文锚注。
- **保持信息粒度**：不把后文细节、机制或常识提前塞进导读或轻概括句。

### 4. 标点规范化与机械校验

```bash
python3 scripts/normalize_chinese_punct.py <slug>.zh.md --dry   # 预览半角标点修复，确认后去掉 --dry
python3 scripts/verify_translation.py <slug>.zh.md              # 自动与同目录 <slug>.en.md 做全量镜像校验
```

- 仅校验局部行区间用 `--pair <(slice_en) <zh_part.md>`；外链冒烟测试加 `--check-links`；中文原文归档加 `--skip-punct`。
- 从源站 HTML 抽取了代码块时，另跑三方一致校验：

```bash
python3 scripts/verify_source_code_blocks.py --html <source.html> --en <slug>.en.md --zh <slug>.zh.md
```

### 5. 人工逐段质量审校

**机械通过不等于译文合格。** 遮住英文独立通读中文，按 [references/translation-rules.md](references/translation-rules.md) 执行**朗读检测 + 茶水间检测 + 6 类翻译腔信号 + 全局一致性扫描**：
- 初次翻译交付流程中，发现必改项直接修正、更新 `updated_at` 并重跑 `verify_translation.py`。
- 用户仅询问某句/全文“是否合适 / 检查一下”时属于**审校请求**，按自然段列出位置、原文、判定（`OK` / `可选优化` / `必改`）与改法，等确认后再改；用户明确排除某处（如“标题不改”）时严格保留。

## 踩坑提醒（Gotchas）

- **Parser 通过不代表渲染无误**：`parse_x_article.py --check` 只证明 `.en.md` 等于当前 parser 输出；读回 `.en.md` 时仍须确认没有截断半句、破碎粗体或残留占位符。遇到原文不可确认的截断，停下报告行号，不猜补。
- **中文粗体闭合边界**：`**加粗内容。**后文` 在严格 CommonMark 下可能因中文标点紧贴汉字而无法渲染成粗体，统一在闭合 `**` 后留空格（`**加粗内容。** 后文`）。
- **图片密集 / 交互式文章先交代边界**：信息图承载主要文字时如实说明“正文已译，图片内嵌英文保持原图”；运行时 WebGL 交互演示（如 ciechanow.ski）先停下确认处理策略。
- **Jina 头的 `Published Time` 不可信**：优先从源站 HTML 的 JSON-LD / meta / 页面署名找真实发布日期；遇到付费墙仅暴露 preview（如 Substack `only_paid`）时先告知，不把 preview 冒充全文。
- **`--check-links` 的反爬与括号边界**：LinkedIn 返回 HTTP 999 是反爬不是死链；URL 含右括号被正则截断时直接 `curl` 复核完整链接，不擅自改动来源链接。
- **汇报口径匹配实际动作**：只改标点或结构叫“结构修复”，对照旧译文润色叫“全文审校”，只有以 `.en.md` 为唯一基准从头重译才能叫“整体重写”。

## 参考文档（按需读取）

- [references/translation-rules.md](references/translation-rules.md)：动笔翻译、查高频领域术语锚点、逐段审校或修复翻译腔时
- [references/source-fetching.md](references/source-fetching.md)：抓取 X Article、普通 X 推文媒体模板、博客/文档 HTML 或排查代码块抽取问题时
- [references/academic-paper.md](references/academic-paper.md)：处理 arXiv / 会议长篇学术论文时
