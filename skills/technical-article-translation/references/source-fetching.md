# 常见来源抓取与结构保真指南

核心要求：**先确保 `.en.md` 与来源原文及渲染效果完全一致，再开始翻译 `.zh.md`。** 下面按来源类型列出抓取路径、媒体模板与渲染保真检查点。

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

基准验收要点：
- `--audit` 有 warning 立刻停下并报告，不要猜未知 atomic/entity 类型。
- `.en.md` 必须由 `--emit-en` 生成并通过 `--check`，不手改单篇英文正文。
- `--check` 通过后仍须通读 `.en.md`：
  - 若是**解析器通用缺陷**导致渲染错乱（如漏转义 `<tag>`、吞进强调空格生成 `-** text**`、泄漏 `XARTICLERAW`/`U+FFFC`/长串不可见 `Cf` 字符、折叠多行 `unstyled` 段落），应在 `parse_x_article.py` 通用层修复并补回归测试，再重跑 `--emit-en` 和 `--check`；
  - 若是**原文自带笔误或平台数据截断**，`.en.md` 保持 parser 输出不动；可从上下文唯一确认的笔误在中文译出正确指代，无法确认的截断则停下报告行号，不猜补。
- **内嵌推文协议**：`TWEET` 实体由 parser 输出声明式 `<figure class="external-embed" data-embed-provider="x" data-embed-id="<id>">` 及 `https://x.com/i/status/<id>` 回退链接；中文稿镜像相同的 provider、id、href 和位置，仅可翻译链接显示文字（如「在 X 上查看原帖」）。
- **中文原文 X Article**：若输出本身就是中文，只保存 `<slug>.zh.md`（frontmatter 设 `language: "zh"`、`review_status: "source-checked"`），用 `parse_x_article.py --check` 验证正文一致，跑 `verify_translation.py --skip-punct` 即可。

### 分支 B：普通 X 推文（`tweet.article` 不存在）

```bash
python3 scripts/inspect_x_post_media.py /tmp/x.json --audit
# 若含图片 / GIF / 视频且本机有 curl 与 ffprobe：
python3 scripts/inspect_x_post_media.py /tmp/x.json --check-media
```

基准验收要点：
- 正文优先使用 `tweet.text`（已展开 URL），缺失时依次回退字符串/对象形式的 `tweet.raw_text`；中文原帖只归档 `.zh.md`（`review_status: "source-checked"`）。
- 作者简介、点赞/转发/浏览数等默认不写入正文。
- 严格按 `tweet.media.all` 顺序输出媒体，不把图片和视频打乱重排；区分**媒体页面 URL**（`x.com/.../photo/1`、`/video/1`，仅作回源链接）和**直接媒体 URL**（`pbs.twimg.com` / `video.twimg.com`）。
- 仅当 `original_media_page` 非空（原文确实携带 `/photo/N` 或 `/video/N`）时才输出下方回源链接，**绝不自行合成**；没有时由 frontmatter `source_url` 回源。
- 媒体提取不等于内容分析：除非用户要求，不下载完整视频、不抽帧、不 OCR、不转录。
- 只有 FxTwitter 失败或缺少正文时才回退 Jina。

#### 普通 X 推文媒体 Markdown 模板

- **图片**（保留原始 URL 与来源 `altText`，不编造 alt）：
  ```markdown
  ![<source_alt_text_or_empty>](<direct_image_url>)
  ```
- **GIF**（选当前可访问最高画质 MP4，保持循环静音并保留控件）：
  ```html
  <video controls autoplay loop muted playsinline preload="metadata" poster="<thumbnail_url>">
    <source src="<highest_reachable_mp4_url>" type="video/mp4">
    当前浏览器不支持 GIF 播放。
  </video>
  ```
- **普通视频**（选当前可访问最高画质 MP4，不自动播放、不默认静音）：
  ```html
  <video controls preload="metadata" poster="<thumbnail_url>">
    <source src="<highest_reachable_mp4_url>" type="video/mp4">
    当前浏览器不支持视频播放。
  </video>
  ```

（若某项媒体 `original_media_page` 非空，可在其下方附一行 `[在 X 查看原始图片/GIF/视频](<original_media_page>)`。）

## 2. 博客与官方文档页

### 首选：Jina（`r.jina.ai`）

```bash
curl -fsSL "https://r.jina.ai/<url>" -o /tmp/page.md
```

清理页面 chrome（`Title:`、`URL Source:`、导航栏、阅读时长、分享按钮、newsletter/CTA 订阅框），但**保留作者署名与全部正文**。抓完必须人工核对 5 件事，确保 `.en.md` 与原页面内容和渲染效果一致：
1. 图片完整且顺序一致；
2. 正文外链未截断；
3. 代码块围栏闭合、缩进与行结构未破坏；
4. 列表、表格与引用层级未压平；
5. 篇幅无隐性截断（明显偏短时立刻换源站 HTML 重抓）。

> **发布日期避坑**：Jina 顶部的 `Published Time:` 常是抓取时刻而非文章真实发布时间；优先从源站 HTML 的 JSON-LD（`datePublished`）、`<meta property="article:published_time">` 或正文/页脚署名获取 `published_at`。

### 回退：源站 HTML 抽取

当 Jina 返回 401/403、超时、截断或破坏排版时，直接抓取源站 HTML（`curl -fsSL -A 'Mozilla/5.0' <url> -o /tmp/source.html`）提取正文容器，并重点防范四类抽取失真：

1. **高亮代码块拆行（Astro / Shiki / Next.js / Webflow）**：
   - 现代站点常把代码渲染为 `<pre><code><span class="line">` 或 `<span class="code-line">` 嵌套 token span。不要对整个 `<code>` 做 `get_text("\n")`（会把每个 token 拆成一行），应按行 span 拼接，并用脚本三方核对：
     ```bash
     python3 scripts/verify_source_code_blocks.py --html /tmp/source.html --en <slug>.en.md --zh <slug>.zh.md
     ```
2. **Substack 自定义域名**：
   - 从 HTML 中的 `window._preloads = JSON.parse(...)` 读取 `_preloads.post` 的元数据与 `body_html`；先检查 `post.audience`，若为 `only_paid` 且只暴露公开 preview，先向用户说明，不把预览冒充全文。
   - 转换前清理 `.subscription-widget-wrap-editor`、订阅表单、图片按钮 SVG，解除 `a.image-link` 放大器外链但保留内部 `img src`。
3. **Webflow 等带嵌入式正文卡片的博客（如 `claude.com/blog`）**：
   - 正文常在 `.u-rich-text-blog`，日期见 `BlogPosting` JSON-LD；其中的 `div.w-embed` 对比卡片、侧栏示例和资源列表是**正文内容而非 chrome**，转换后须读回确认没有把标题和正文粘成一行或把配置示例压成普通段落。
4. **文档站框架残留（如 Astro / OpenAI Docs）**：
   - 优先从 `article.prose` / `article` / `main` 抽取，清除 `astro:end` 等框架残留；URL 中影响渲染内容的 query（如 `?model=...`）原样保留在 `source_url`。

## 3. 交互式 / WebGL 文章

若正文反复出现 “drag the slider / in the demonstration below” 且静态图片为 0（演示全靠运行时 WebGL/Canvas JS 渲染，如 ciechanow.ski）：
- 先停下向用户说明 Markdown 无法运行交互程序，给出 3 个选择：
  1. 全文翻译 + 顶部注明交互演示见原文；
  2. 全文翻译 + 把“见下方演示”改写为自洽提示（推荐）；
  3. 改为短导读 + 原文链接。

## 4. 校验与引号修复提醒

- `verify_translation.py` 报告 `ASCII quote near CJK` 时，`normalize_chinese_punct.py` 默认不改有歧义的成对直引号；可人工或在保留 frontmatter 不动的前提下将正文成对直引号统一为「」或“”，再重跑 `verify_translation.py`。
- `--check-links` 遇到 LinkedIn HTTP 999（反爬）会记为 warning；若 URL 含右括号导致正则截断报 404，直接用 `curl -I` / `curl -L` 复核原文完整 URL，不改动来源链接。
