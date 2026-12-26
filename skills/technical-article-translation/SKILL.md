---
name: technical-article-translation
description: "抓取英文技术文章、博客、官方文档、X Article、X 推文或学术论文，生成结构 1:1 镜像的英文基准稿（.en.md）与自然忠实的中文译稿（.zh.md），并对长篇学术论文支持单文件中文深度阐释；附带 X Article 解析、X 媒体审计、标点规范化与结构/代码块校验脚本。Use when the user asks to translate, review, or rewrite an English technical article, blog post, docs page, X/Twitter post, X Article, or arXiv paper into Chinese Markdown (翻译技术文章、英文博客、X 文章、论文解读、审校译文)."
compatibility: Requires Python 3.9+ (stdlib only), curl for fetching remote pages/FxTwitter JSON, and optional ffprobe when verifying X GIF/video media.
---

# 技术文章翻译（英译中）

将英文技术内容（博客、文档页、X Article、X 推文、本地 Markdown 或论文）加工为结构保真、读感自然的中文 Markdown。本技能纯粹负责内容抓取、翻译与本地校验，不耦合外部发布或同步工具；所有脚本均基于 Python 标准库，无需安装第三方包。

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

多篇文章严格一篇一篇做完再开下一篇；**单篇文章必须由同一个上下文一气呵成**，禁止拆给多个子 Agent 分段翻译或用脚本拼接正文。

### 1. 判断来源并生成基准稿

抓取细节、特殊站点与媒体处理见 [references/source-fetching.md](references/source-fetching.md)：

- **X / Twitter URL**：先请求 FxTwitter JSON 判断 `tweet.article` 是否存在，不要凭链接猜：
  - **X Article**（有 `tweet.article`）：用 `python3 scripts/parse_x_article.py <json> --audit` 检查无 warning 后，用 `--emit-en` 生成 `<slug>.en.md`，再用 `--check <slug>.en.md` 验证逐字节一致。
  - **普通 X 推文**（无 `tweet.article`）：用 `python3 scripts/inspect_x_post_media.py <json> --audit`（含媒体再加 `--check-media`）提取正文与原始/最高画质媒体。
- **博客 / 文档页**：优先用 Jina（`curl -sL "https://r.jina.ai/<url>"`）抓取并清理页面 chrome（导航、分享按钮、订阅框等）；Jina 失败、403 或疑似截断时，直接抓取源站 HTML 抽取正文并通读确认完整。
- **学术论文**：按 [references/academic-paper.md](references/academic-paper.md) 优先获取 arXiv source / LaTeX 或 ar5iv HTML。

### 2. 写入标准 YAML Frontmatter

所有字符串值用双引号包裹，避免冒号解析失败：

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

- `published_at` 填原文真实发布日期（不把 Jina 抓取时间当发布日期）；`fetched_at` / `updated_at` 取实际执行后的真实 UTC 时间。
- 英文基准稿标 `review_status: "source-checked"`；中文初稿标 `draft`，未经用户确认不改 `reviewed`。

### 3. 逐段忠实翻译（结构镜像，内容翻译）

先读 [references/translation-rules.md](references/translation-rules.md) 定基调，再按自然段逐段从英文基准翻译到 `<slug>.zh.md`：

- **必须原样保留**：标题层级、列表、引用、表格、分隔线、图片/视频位置与 URL、代码围栏（language 与代码逐字节一致）、行内代码（内容与顺序一致）、外部嵌入 `<figure class="external-embed" ...>` 协议标识，以及原文中供读者直接复制执行的 prompt / 配置片段。
- **必须翻译**：正文、标题、图注、非代码的教学标签；英文语义演示句（如双关、同词异义）在代码块外附简短中文括注。
- **保持信息粒度**：不把后文细节、机制或常识提前塞进导读或轻概括句。

### 4. 标点规范化与机械校验

```bash
python3 scripts/normalize_chinese_punct.py <slug>.zh.md --dry   # 预览半角标点修复，确认后去掉 --dry
python3 scripts/verify_translation.py <slug>.zh.md              # 自动与同目录 <slug>.en.md 做全量镜像校验
```

- 仅校验局部行区间时用 `--pair <(slice_en) <zh_part.md>`；需要外链冒烟测试加 `--check-links`；中文原文归档加 `--skip-punct`。
- 若从源站 HTML 抽取了高亮代码块，额外跑三方校验：

```bash
python3 scripts/verify_source_code_blocks.py --html <source.html> --en <slug>.en.md --zh <slug>.zh.md
```

### 5. 人工逐段质量审校

**机械通过不等于译文合格。** 遮住英文独立通读中文，按 [references/translation-rules.md](references/translation-rules.md) 执行**朗读检测 + 茶水间检测 + 6 类翻译腔信号 + 全局一致性扫描**：
- 发现必改项（读感卡顿、搭配生硬、隐喻变重、术语不统一、增译/漏译）直接修正，更新 `updated_at` 并重跑 `verify_translation.py`。
- 用户要求“审校 / 逐段检查”时，按自然段列出位置、对应原文、判定（`OK` / `可选优化` / `必改`）与改法；仅询问“是否合适”时先给修改建议再动手。

## 踩坑提醒（Gotchas）

- **`.en.md` 是只读基准**：X Article 的 `.en.md` 必须由 `parse_x_article.py --emit-en` 生成，不手改原文错字或破碎样式边界；中文按可确认原意译通。遇到原文句尾疑似截断、无法从上下文确认时停下报告，不猜补。
- **可复制 prompt / 配置不一定在代码围栏里**：斜体引文、blockquote 或普通段落中若明确提示“直接复制使用”，内容逐字保留不译，只译前后说明。
- **图片密集 / 交互式文章先交代边界**：信息图承载主要文字时，如实说明“正文已译，图片内嵌英文保持原图”；运行时 WebGL 交互演示（如 ciechanow.ski）先停下让用户决定翻译策略，不要留一堆悬空“见下方演示”。
- **Jina 头的 `Published Time` 不可信**：优先从源站 HTML 的 JSON-LD / meta / 页面署名找真实发布日期；遇到付费墙仅暴露公开 preview（如 Substack `only_paid`）时先告知，不把 preview 冒充全文。
- **`--check-links` 的反爬与括号边界**：LinkedIn 返回 HTTP 999 是反爬不是死链；URL 含右括号（如维基百科词条）被正则截断时直接 `curl` 复核完整链接，不擅自删改来源链接。
- **汇报口径匹配实际动作**：只修了标点或结构标记叫“结构修复”，对照旧译文润色叫“全文审校”，只有以 `.en.md` 为唯一基准从头重译才能叫“整体重写”。

## 参考文档（按需读取）

- [references/translation-rules.md](references/translation-rules.md)：动笔翻译、逐段审校或修复翻译腔时
- [references/source-fetching.md](references/source-fetching.md)：抓取 X Article、普通 X 推文媒体、博客/文档 HTML 或排查代码块抽取问题时
- [references/academic-paper.md](references/academic-paper.md)：处理 arXiv / 会议长篇学术论文时
