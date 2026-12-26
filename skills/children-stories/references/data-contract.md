# 数据契约与状态模型

## 1. `library.json`（库级属性）

```json
{
  "version": 1,
  "name": "儿童故事库（3–6 岁睡前 / 亲子共读）",
  "audience_profile": "preschool",
  "word_count_range": [1000, 2200],
  "reading_minutes": [5, 10],
  "parent_note_heading": "给大人的朗读小批注",
  "created_at": "2026-12-26T05:30:00Z"
}
```

- `audience_profile` 必填：`prenatal` | `toddler` | `preschool` | `early-reader` | `custom`
- `custom` 档位应补充非空 `audience_notes`（说明目标听众、语感与选材红线）。

## 2. `sources.json`（核验过的来源版本）

每条记录表示一个**具体版本**（书目/合集级，不塞单篇故事）。

```json
{
  "version": 1,
  "sources": [
    {
      "id": "gutenberg-21",
      "title": "Three Hundred Aesop's Fables",
      "author": "Aesop",
      "translator": "George Fyler Townsend",
      "source_name": "Project Gutenberg",
      "catalog_url": "https://www.gutenberg.org/ebooks/21",
      "text_url": "https://www.gutenberg.org/cache/epub/21/pg21.txt",
      "language": "en",
      "license": "Public Domain",
      "license_evidence": "Project Gutenberg eBook #21 文件头声明该英译版属美国公版",
      "status": "verified_source"
    }
  ]
}
```

必填非空字符串字段：`id`、`title`、`source_name`、`catalog_url`、`text_url`、`language`、`license`、`status`（必须为 `verified_source`）。可选：`author`、`translator`、`metadata_url`、`license_evidence`。

## 3. `stories.json`（唯一去重台账）

以故事 `id`（即 `slug`）为键的对象；凡已处理、进行中或判断跳过的故事永久保留，防止重复劳动。

### 已完成（`status: "done"`）

```json
{
  "crow-and-pitcher": {
    "id": "crow-and-pitcher",
    "story_key": "gutenberg-21::the-crow-and-the-pitcher",
    "title": "The Crow and the Pitcher",
    "title_zh": "乌鸦喝水",
    "source_id": "gutenberg-21",
    "source_locator": "The Crow and the Pitcher",
    "source_language": "en",
    "audience_profile": "preschool",
    "status": "done",
    "raw_path": "raw/crow-and-pitcher.en.md",
    "translation_path": "raw/crow-and-pitcher.zh.md",
    "adapted_path": "adapted/crow-and-pitcher.zh.md",
    "updated_at": "2026-12-26T05:40:00Z"
  }
}
```

- `story_key` 必须以 `<source_id>::` 开头，且全库唯一。
- 路径字段统一使用相对 `<library_dir>` 的路径，便于整库迁移与校验。
- 非中文原文（`source_language` 非 `zh` / `zh-*`）的 `done` 记录必须同时具备 `raw_path`、`translation_path`、`adapted_path`；中文原文省略 `translation_path`。

### 进行中（`status: "in_progress"`）

中途暂停时使用（如已保存原文与译文，尚未写朗读版）；填已落盘的对应路径即可，下次优先续做。

### 已跳过（`status: "skipped"`）

```json
{
  "bluebeard": {
    "id": "bluebeard",
    "story_key": "gutenberg-29021::bluebeard",
    "title": "Bluebeard",
    "source_id": "gutenberg-29021",
    "source_locator": "Bluebeard",
    "audience_profile": "prenatal",
    "status": "skipped",
    "skip_reason": "unsuitable_for_audience",
    "reason": "核心情节依赖杀妻与血腥密室，弱化即破坏原作主线",
    "updated_at": "2026-12-26T05:45:00Z"
  }
}
```

- `skip_reason` 必填，取值为：`license_unclear`（版权不清或现代译本）| `incomplete_text`（文本残缺/节选）| `unsuitable_for_audience`（不适龄）。
- `reason` 必填，简明说明判断依据。
- `skipped` 条目**不得保留** `raw_path`、`translation_path`、`adapted_path`，磁盘上也不得遗留对应正文文件。

## 4. Markdown Frontmatter 规范

### 原文（`raw/<slug>.<lang>.md`）

由 `scripts/fetch_source.py extract` 自动生成：

```yaml
---
title: "The Crow and the Pitcher"
author: "Aesop"
translator: "George Fyler Townsend"
source_name: "Project Gutenberg"
source_url: "https://www.gutenberg.org/ebooks/21"
source_locator: "The Crow and the Pitcher"
license: "Public Domain"
language: "en"
story_key: "gutenberg-21::the-crow-and-the-pitcher"
---
```

### 忠实译文（`raw/<slug>.zh.md`，仅非中文原文）

```yaml
---
title: "乌鸦喝水"
source_title: "The Crow and the Pitcher"
story_key: "gutenberg-21::the-crow-and-the-pitcher"
raw_path: "raw/crow-and-pitcher.en.md"
language: "zh"
kind: "translation"
---
```

### 朗读改编版（`adapted/<slug>.zh.md`）

```yaml
---
title: "乌鸦喝水"
source_title: "The Crow and the Pitcher"
story_key: "gutenberg-21::the-crow-and-the-pitcher"
audience_profile: "preschool"
raw_path: "raw/crow-and-pitcher.en.md"
translation_path: "raw/crow-and-pitcher.zh.md"
language: "zh"
kind: "adapted"
---
```

（中文原文省略 `translation_path`。）
