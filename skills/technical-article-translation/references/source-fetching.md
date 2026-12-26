# 常见来源抓取与结构保真指南

按来源类型选择抓取路径；基准稿必须完整、干净，再开始翻译。

## 1. X / Twitter URL（先分类，不猜测）

所有 X 链接先请求 FxTwitter JSON 判断形态：

```bash
curl -fsSL "https://api.fxtwitter.com/<user>/status/<id>" -o /tmp/x.json
python3 -c "import json; d=json.load(open('/tmp/x.json')); print('article' in d.get('tweet',{}))"
```

### 分支 A：X Article（`tweet.article` 存在）

```bash
python3 scripts/parse_x_article.py /tmp/x.json --audit
python3 scripts/parse_x_article.py /tmp/x.json --emit-en > <output_dir>/<slug>.en.md
python3 scripts/parse_x_article.py /tmp/x.json --check <output_dir>/<slug>.en.md
```

要点：
- `--audit` 有 warning 立刻停下并报告，不要猜未知 atomic/entity 类型。
- `.en.md` 必须由 `--emit-en` 产出并保持正文逐字节一致，不手改英文原文（即使原文有笔误或破碎的粗体/链接边界，中文按可确认语义自然翻译即可）。
- `--audit` / `--check` 通过后仍要通读 `.en.md`，确认原文没有截断半句、图片是否承载主要文字（信息图内嵌英文不擅自 OCR 塞进正文，交付时如实说明）。
- **内嵌推文协议**：`TWEET` 实体由 parser 输出声明式 `<figure class="external-embed" data-embed-provider="x" data-embed-id="<id>">` 及 `https://x.com/i/status/<id>` 回退链接；中文稿镜像相同的 provider、id、href 和位置，仅可翻译链接显示文字。
- **中文原文 X Article**：若输出已经是中文，只保存 `<slug>.zh.md`（frontmatter 设 `language: "zh"`、`review_status: "source-checked"`），用 `parse_x_article.py --check` 验证正文一致，跑 `verify_translation.py --skip-punct` 即可。

### 分支 B：普通 X 推文（`tweet.article` 不存在）

```bash
python3 scripts/inspect_x_post_media.py /tmp/x.json --audit
# 若含图片 / GIF / 视频且本机有 curl 与 ffprobe：
python3 scripts/inspect_x_post_media.py /tmp/x.json --check-media
```

要点：
- 正文优先用 `tweet.text`（已展开 URL），缺失时回退 `tweet.raw_text`；中文原帖只归档 `.zh.md`（`review_status: "source-checked"`）。
- 媒体按 `tweet.media.all` 顺序保留：
  - **图片**：保留 FxTwitter 返回的原始尺寸 URL 与来源 `altText`，不擅自降分辨率或编造 alt。
  - **GIF**：选最高画质可用 MP4，用 `<video controls autoplay loop muted playsinline>`（或按需去 controls）呈现，不用静态缩略图替代。
  - **视频**：选最高画质可用 MP4，用 `<video controls preload="metadata">` 呈现。
  - 区分**媒体页面 URL**（`x.com/.../photo/1`、`/video/1`，返回 HTML，只能作回源链接）和**直接媒体 URL**（`pbs.twimg.com` / `video.twimg.com`）；来源未提供媒体页面链接时不合成猜测。
- 媒体提取不等于内容分析：除非用户要求，不下载完整视频、不抽帧、不 OCR、不转录。
- 只有 FxTwitter 失败或缺少正文时才回退 Jina。

## 2. 博客与官方文档页

### 首选：Jina（`r.jina.ai`）

```bash
curl -fsSL "https://r.jina.ai/<url>" -o /tmp/page.md
```

清理页面 chrome（`Title:`、`URL Source:`、导航栏、阅读时长、分享按钮、newsletter/CTA 订阅框），但**保留作者署名与全部正文**。抓完必须人工核对 5 件事：
1. 图片完整且顺序一致；
2. 正文外链未截断；
3. 代码块围栏闭合、缩进未丢；
4. 列表与引用层级未压平；
5. 篇幅是否被隐性截断（明显偏短时换源站 HTML 重抓）。

> **发布日期避坑**：Jina 顶部的 `Published Time:` 常是抓取时刻而非文章真实发布时间；优先从源站 HTML 的 JSON-LD（`datePublished`）、`<meta property="article:published_time">` 或正文/页脚署名获取 `published_at`。

### 回退：源站 HTML 抽取

当 Jina 返回 401/403、超时、截断或破坏代码块时，直接抓取源站 HTML（`curl -fsSL -A 'Mozilla/5.0' <url> -o /tmp/source.html`）并提取正文容器（如 `article.prose`、`article`、`main`、Webflow `.u-rich-text-blog`）：

- **高亮代码块避坑**：很多现代站点（Astro/Shiki、Next.js、Webflow、文档站）把代码渲染为 `<pre><code><span class="line">` 或 `<span class="code-line">` 嵌套 token span。不能对整个 `<code>` 做 `get_text("\n")`，否则每个 token 会被拆成一行；应按行 span 拼接，并用脚本三方核对：
  ```bash
  python3 scripts/verify_source_code_blocks.py --html /tmp/source.html --en <slug>.en.md --zh <slug>.zh.md
  ```
- **Substack 自定义域名**：可从 HTML 里的 `window._preloads` 读取 `post` 元数据与 `body_html`；先检查 `post.audience`，若是 `only_paid` 且只暴露公开 preview，先向用户说明，不把预览冒充全文。
- **未加围栏的配置/代码示例**：源站把 JSON / YAML / TOML / shell 输出成普通段落块或 blockquote 时，翻译阶段仍按代码逐行保留，不翻译配置 key 或命令。

## 3. 交互式 / WebGL 文章

若站点正文反复出现 “drag the slider / in the demonstration below” 且静态图片为 0（演示全靠运行时 WebGL/Canvas JS 渲染，如 ciechanow.ski）：
- 先停下向用户说明 Markdown 无法运行交互程序，给出 3 个选择：
  1. 全文翻译 + 顶部注明交互演示见原文；
  2. 全文翻译 + 把“见下方演示”改写为自洽提示（推荐）；
  3. 改为短导读 + 原文链接。

## 4. 校验与引号修复提醒

- `verify_translation.py` 报告 `ASCII quote near CJK` 时，`normalize_chinese_punct.py` 默认不处理有歧义的成对直引号；可人工或在保留 frontmatter 不动的前提下将正文成对直引号统一为中文引号「」或“”，再重跑 `verify_translation.py`。
- `--check-links` 遇到 LinkedIn HTTP 999（反爬）会记作 warning；若 URL 含右括号导致正则截断报 404，直接用 `curl -I` / `curl -L` 复核原文完整 URL，不改动来源链接。
