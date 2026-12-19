# 数据契约与状态模型

## 1. `library.json`（库级配置，随故事库提交）

```json
{
  "version": 1,
  "name": "睡前儿童故事库",
  "audience_profile": "preschool",
  "target_language": "zh",
  "word_count_range": [1000, 2200],
  "reading_minutes": [5, 10],
  "parent_note_heading": "给大人的朗读小批注",
  "created_at": "2026-12-19T15:00:00Z"
}
```

- `audience_profile`：`prenatal` | `toddler` | `preschool` | `early-reader` | `custom`
- 旧版未创建 `library.json` 的故事库（如既有 `prenatal-stories`）仍可通过 `validate_library.py` 校验（脚本会输出提示性 warning，不会报错中止）。

## 2. `sources.json`（来源版本注册表）

每条记录表示一个**具体版本**（不是单篇故事）。只有新增或纠正来源版本时才修改它。

```json
{
  "version": 1,
  "sources": [
    {
      "id": "gutenberg-21",
      "title": "Aesop's Fables",
      "author": "Aesop",
      "translator": "V. S. Vernon Jones",
      "source_name": "Project Gutenberg",
      "catalog_url": "https://www.gutenberg.org/ebooks/21",
      "metadata_url": "https://www.gutenberg.org/ebooks/21",
      "text_url": "https://www.gutenberg.org/cache/epub/21/pg21.txt",
      "language": "en",
      "license": "Public Domain",
      "license_evidence": "具体版本公版声明链接或摘要",
      "status": "verified_source"
    }
  ]
}
```

必填非空字符串字段：`id`、`title`、`source_name`、`catalog_url`、`text_url`、`language`、`license`、`status`（必须为 `verified_source`）。

## 3. `queue.json`（待处理单篇候选）

只存放已在某个来源正文中定位、经过初步筛查但尚未完成处理的**单篇故事**。允许状态：`candidate`、`fetch_failed`。

```json
{
  "updated_at": "2026-12-19T15:10:00Z",
  "items": [
    {
      "id": "crow-and-pitcher",
      "story_key": "gutenberg-21::the-crow-and-the-pitcher",
      "title": "The Crow and the Pitcher",
      "source_id": "gutenberg-21",
      "source_locator": "The Crow and the Pitcher",
      "status": "candidate",
      "priority": 30,
      "reason": "完整短寓言，逻辑清晰，需阅读全文确认"
    }
  ]
}
```

约束：
- `story_key` 必须以 `<source_id>::` 开头，且不得与 `manifest.json` 或 `queue.json` 中其他项重复。
- `priority` 为整数，越大越优先处理。

## 4. `manifest.json`（永久台账）

以故事 `id`（即 `slug`）为顶层键的对象；凡完成版权判断、内容判断或进入加工链的故事永久保留，阻塞项亦不删除。

```json
{
  "crow-and-pitcher": {
    "id": "crow-and-pitcher",
    "story_key": "gutenberg-21::the-crow-and-the-pitcher",
    "title": "The Crow and the Pitcher",
    "title_zh": "乌鸦喝水",
    "source_id": "gutenberg-21",
    "source_locator": "The Crow and the Pitcher",
    "audience_profile": "preschool",
    "license": "Public Domain",
    "license_url": "https://www.gutenberg.org/ebooks/21",
    "status": "adaptation_verified",
    "translation_status": "verified",
    "raw_path": "raw/crow-and-pitcher.en.md",
    "translation_path": "raw/crow-and-pitcher.zh.md",
    "adapted_path": "adapted/crow-and-pitcher.zh.md",
    "invariants": {
      "protagonists": ["一只口渴的乌鸦"],
      "central_conflict": "水罐口窄水位低，乌鸦够不到水",
      "key_events": ["发现半罐水", "尝试直接喝失败", "逐颗衔石子投入罐中", "水位上升喝到水"],
      "causal_chain": "耐心逐次投入石子使水位持续升高，最终解决困境",
      "ending": "乌鸦顺利喝到水，解了渴",
      "meaning": "遇到困难时动脑筋、一步步坚持，能找到解决办法",
      "original_tone": "简明克制、注重观察与机智"
    },
    "fetched_at": "2026-12-19T15:12:00Z",
    "updated_at": "2026-12-19T15:25:00Z"
  }
}
```

- 阻塞项至少保留：`id`、`story_key`、`title`、`source_id`、`source_locator`、`status`（`blocked_*`）、`reason`、`audience_profile`（如适用）、`judged_at`。
- `raw_path`、`translation_path`、`adapted_path` 统一使用相对 `<library-dir>` 的路径，便于 `validate_library.py --check-files` 校验，也便于故事库整体迁移。
- 中文来源不生成第二份译文，`translation_status` 记为 `not_applicable_source_zh`，省略 `translation_path`。

## 5. 状态机

| 状态 | 含义 |
| --- | --- |
| `blocked_license_unclear` | 版权不清或现代译本不可复用（不保存原文） |
| `blocked_incomplete_source_text` | 原文残缺、节选或边界不清 |
| `blocked_unsuitable_for_audience` | 保留不变量的前提下不适合目标受众档位（旧库 `blocked_unsuitable_for_prenatal_adaptation` 兼容识别） |
| `license_verified` | 已复核版本与授权并从队列移入台账 |
| `raw_collected` | 已保存完整来源原文 |
| `translated_draft` | 已完成初译，待逐段核验 |
| `translation_verified` | 译文已逐段核验无漏译错译增译 |
| `adaptation_eligible` | 抽出 7 项不变量并再次确认可适配 |
| `adapted_draft` | 已写出朗读适配初稿，待四方复核 |
| `adaptation_verified` | 已通过四方复核（内容生产完成态） |
| `reviewed` | 经用户明确审阅认可 |

> 如读取带历史发布状态的旧库，校验脚本也会向后兼容 `published` 状态，但线上发布不属于本技能职责。

## 6. Markdown Frontmatter 规范

时间字段统一使用真实 UTC `YYYY-MM-DDTHH:MM:SSZ`；字段命名兼容常见静态站点与 Obsidian 等 Markdown 工具。

### 来源原文（`raw/<slug>.<source-lang>.md`）

```yaml
---
title: "来源内单篇标题"
description: "一句话摘要（可选）"
author: ""
source_url: "目录页 URL"
fetched_at: "YYYY-MM-DDTHH:MM:SSZ"
updated_at: "YYYY-MM-DDTHH:MM:SSZ"
language: "en"
source_work_title: "作品集标题"
source_story_title: "来源内单篇标题"
source_text_url: "正文 URL"
source_locator: "篇名、章节或稳定定位"
source_name: "来源平台"
source_translator: ""
license: "Public Domain"
license_url: "权利证据 URL"
story_key: "<source_id>::<normalized-title>"
status: "raw_collected"
---
```

### 忠实译文（`raw/<slug>.zh.md`）

与原文保持同样追溯字段，调整：
- `language: "zh"`
- `raw_source_path: "raw/<slug>.<source-lang>.md"`
- `translation_status: "verified"`（核验前为 `draft`）
- `status: "translation_verified"`

### 朗读适配稿（`adapted/<slug>.zh.md`）

在追溯字段基础上增加：
- `language: "zh"`
- `audience_profile: "preschool"`（与 `library.json` 一致）
- `raw_source_path: "raw/<slug>.<source-lang>.md"`
- `translation_path: "raw/<slug>.zh.md"`（中文原版可省略）
- `status: "adaptation_verified"`（经用户确认后可更新为 `reviewed`）
