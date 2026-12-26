# 学术论文中文深度阐释流程

arXiv / 会议论文（尤其是 20+ 页长论文）包含大量公式、图表、prompt、评估表格与附录；逐段双语镜像既笨重又不贴合读者读论文的目标。

**默认做法**：只生成一份中文深度阐释 `<slug>.zh.md`，不生成 `.en.md`（除非用户明确要求逐段全文翻译或双语文件）。

## 1. 抓取来源（按可靠度优先）

1. **arXiv 元数据 + LaTeX 源码**（最准确，结构与公式无损）：
   ```bash
   curl -fsSL "https://export.arxiv.org/api/query?id_list=<arxiv-id>"
   curl -fsSL -o /tmp/source.tar.gz "https://arxiv.org/e-print/<arxiv-id>"
   ```
   若含 `main.tex` 与分章节 `.tex`，按 `\input{...}` 顺序阅读，忽略 LaTeX 注释、`%` 行、`\iffalse ... \fi` 草稿块和作者批注宏，不把注释旧稿当正文。
2. **ar5iv HTML**（快速读正文和原图链接）：
   ```bash
   curl -fsSL --max-time 60 "https://r.jina.ai/https://ar5iv.labs.arxiv.org/html/<arxiv-id>" -o /tmp/paper.md
   ```
3. **PDF 文本抽取**：仅当源码与 ar5iv 均不可用时回退。

## 2. Frontmatter 模板

```yaml
---
title: "中文标题：一句话说清核心贡献"
original_title: "Original Paper Title"
author: "作者列表"
institution: "机构"
published_at: "YYYY-MM-DD 或会议年份"
fetched_at: "YYYY-MM-DDTHH:MM:SSZ"
updated_at: "YYYY-MM-DDTHH:MM:SSZ"
source_url: "https://arxiv.org/abs/<id>"
code_url: "https://github.com/..."
language: "zh"
review_status: "draft"
---
```

`code_url` / `demo_url` 有则填，无则省略；`fetched_at` / `updated_at` 取真实 UTC 时间。

## 3. 组织结构（参考起点，按论文主线调整）

保持“**问题 → 方法 → 证据 → 边界 → 实践启发**”的阅读顺序：

```markdown
# 中文标题：核心一句话

## 一句话讲清楚
## 一、它要解决什么问题
## 二、核心方法与架构
## 三、实验设计与工程细节
## 四、评估结果怎么看
## 五、失败模式与边界
## 六、对实践有什么启发
## 附录：关键 Prompt / 对话样本 / 评估样本（如原文包含）
```

## 4. 必须保真、不能被中文概括吞掉的内容

- **完整 prompt 模板**：用代码块或引用块整块保留，不改变量与占位符。
- **Agent 对话 / 评测样本**：保留关键英文对白，可在段落后附中文说明。
- **关键原图**：优先保留 ar5iv / 官方稳定图片链接。
- **评估数据与统计量**：数值、指标名、μ、σ、p、Cohen's d 等原样保留，不编造“提升百分比”。
- **核心公式**：用 LaTeX 或纯文本保留，不用纯文字解释替代公式本体。
- **数据集、系统、baseline 名称**：首次出现附简短解释，后续保留原名。

## 5. 质量门

交付前确认：
1. 元数据来自 arXiv API 或论文首页，不靠猜；
2. 主线完整覆盖问题、方法、实验、结论与局限；
3. 所有数值、图表、公式和 prompt 可回溯到原文；
4. 运行 `python3 scripts/verify_translation.py --no-pair-check <slug>.zh.md` 检查 frontmatter、代码围栏与中文标点；
5. 按 [translation-rules.md](translation-rules.md) 通读去除翻译腔，`review_status` 保持 `draft`。
