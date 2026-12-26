#!/usr/bin/env python3
"""Parse an fxtwitter X Article JSON into clean markdown body.

X Articles (long-form tweets) come through the fxtwitter API as a Draft.js
content structure, NOT plain text. Jina/r.jina.ai mangles them. Use:

 curl -sL "https://api.fxtwitter.com/<user>/status/<id>" -o /tmp/art.json
 python3 parse_x_article.py /tmp/art.json

The structure is:
 tweet.article.content.blocks[] ordered content blocks
 tweet.article.content.entityMap[] {key, value:{type:LINK|MEDIA|MARKDOWN, data}}
   For fxtwitter list-form entityMap, block.entityRanges[].key resolves by the
   wrapper's internal `key` field. Do not assume the array index is the lookup
   key; some payloads have wrapper keys that differ from array indices.
 tweet.article.media_entities[] media_id -> image/gif/video descriptor. X
   "GIFs" are usually delivered as MP4 variants. Preserve their animated
   source, but render them with GIF semantics — autoplay + loop + muted +
   playsinline and NO controls — because short control bars obscure the visual
   content. True ApiVideo media keeps controls.
 tweet.article.cover_media cover image
 tweet.article.title

Each block has:
 type: unstyled | header-one|two|three | unordered-list-item
 | ordered-list-item | blockquote | code-block | atomic(=image or markdown)
 text: the block text
 entityRanges[]: {offset, length, key} -> resolve LINK/MEDIA/MARKDOWN via entityMap
 inlineStyleRanges[]: {offset, length, style: Bold|Italic|Code}

Links are anchored at EXACT offset/length within the block text, so you must
splice them in descending offset order (no overlaps in practice).

MARKDOWN entities (code blocks, formatted blocks) are embedded as atomic blocks
referencing entityMap entries of type "MARKDOWN" with a "markdown" data field.

Prints markdown body to stdout. Frontmatter + cover + H1 title are emitted as
comments at the top for you to lift into your own YAML frontmatter; the actual
body starts after the '<!-- BODY -->' marker.

Covers the common block/entity types. If an article uses a block type not
handled here (rare), it falls through to plain paragraph text - eyeball the
output and extend BLOCK_PREFIX if needed.

MAINTENANCE — adding support for a new atomic entity type
---------------------------------------------------------
atomic entity types are an OPEN set (known: MEDIA, MARKDOWN, DIVIDER, TWEET,
LATEX). --audit warns + exits 1 on any unhandled type, never drops silently.
To add one:
  1. add the type name to KNOWN_ATOMIC
  2. add an `elif t == "<TYPE>"` branch in build_entity_map
  3. add an `if etype == "<TYPE>"` render + audit-count branch in parse()
Render principle: render faithfully what the source JSON gives; never invent
missing info. TWEET only has tweetId, so emit the shared declarative external
embed protocol with a handle-agnostic /i/status/<id> fallback link. Do not
perform a network lookup or guess an author handle.

PITFALL — the payload is NOT always in entity.data. Most types carry their
content in entity.data.<field> (MARKDOWN -> data.markdown, TWEET ->
data.tweetId), but LATEX is the exception: its data holds only an opaque
entityKey UUID; the real text lives in the atomic BLOCK's own `text` field,
read via b.get("text") in parse(). Dump one entity of the new type first to
confirm where the payload actually is.

REGRESSION PROOF — after extending, prove zero regression by diffing the OLD
vs NEW parser stdout on the same article that does NOT contain the new type;
IDENTICAL == pure no-op:
  git show HEAD:skills/technical-article-translation/scripts/parse_x_article.py > /tmp/old.py
  curl -sL "https://api.fxtwitter.com/<user>/status/<id>" -o /tmp/reg.json
  diff <(python3 /tmp/old.py /tmp/reg.json 2>/dev/null) <(python3 parse_x_article.py /tmp/reg.json 2>/dev/null) && echo IDENTICAL
Do NOT use `--check` against an old .en.md as the regression test: it FAILs on
pre-existing drift (cover+H1 convention, curly vs straight quotes from
fxtwitter, trailing whitespace) unrelated to your change.
"""
import argparse
import json
import re
import sys
from collections import Counter

KNOWN_ATOMIC = {"MEDIA", "MARKDOWN", "DIVIDER", "TWEET", "LATEX", "TEXT", "LINK"}
TWEET_ID_RE = re.compile(r"^[0-9]+$")


def pick_video_variant(variants):
    """Return the best mp4 variant URL from X media variants.

    X stores animated GIFs as short MP4 files (ApiGif with tweet_video/*.mp4),
    not as .gif image URLs. Treat those as playable media; using the preview
    JPG in markdown image syntax would lose the original dynamic resource.
    """
    mp4s = [v for v in (variants or []) if v.get("content_type") == "video/mp4" and v.get("url")]
    if not mp4s:
        return None
    mp4s.sort(key=lambda v: v.get("bit_rate") or 0, reverse=True)
    return mp4s[0].get("url")


def build_media_map(media_entities):
    m = {}
    for me in media_entities or []:
        mi = me.get("media_info", {})
        typename = mi.get("__typename", "")
        preview = (mi.get("preview_image") or {}).get("original_img_url")
        video_url = mi.get("original_video_url") or pick_video_variant(mi.get("variants"))
        image_url = mi.get("original_img_url") or preview

        if typename == "ApiGif":
            kind = "gif"
            url = video_url or image_url
        elif "Video" in typename or video_url:
            kind = "video"
            url = video_url or image_url
        else:
            kind = "image"
            url = image_url

        m[str(me.get("media_id"))] = {
            "kind": kind,
            "url": url,
            "preview_url": preview,
            "content_type": "video/mp4" if video_url else "image",
        }
    return m


def build_entity_map(entity_map, mid2url):
    # fxtwitter returns entityMap as a list of {key, value} wrappers; standard
    # Draft.js uses a dict keyed by string index. Normalize both to an iterable
    # of (key, value) pairs.
    if isinstance(entity_map, dict):
        pairs = [(k, v) for k, v in entity_map.items()]
    else:
        # fxtwitter emits entityMap as a list of wrappers. The block
        # entityRanges key resolves by each wrapper's internal `key` field, not
        # by the array index. Some payloads have wrapper keys that differ from
        # indices; using indices swaps code blocks/media/dividers while still
        # looking structurally valid.
        pairs = [(e.get("key"), e.get("value", {})) for e in (entity_map or [])]
    ent = {}
    for key, v in pairs:
        k = str(key)
        v = v or {}
        t = v.get("type")
        d = v.get("data", {})
        if t == "MEDIA":
            items = [mid2url.get(str(it.get("mediaId"))) for it in d.get("mediaItems", [])]
            ent[k] = ("MEDIA", [it for it in items if it])
        elif t == "LINK":
            ent[k] = ("LINK", d.get("url"))
        elif t == "MARKDOWN":
            # Code blocks and formatted blocks embedded as atomic entities
            ent[k] = ("MARKDOWN", d.get("markdown", ""))
        elif t == "TWEET":
            # Embedded X post. Source JSON only carries the tweetId; parse()
            # validates it and emits the shared external-embed protocol with a
            # handle-independent fallback URL — no network call or guessing.
            ent[k] = ("TWEET", str(d.get("tweetId") or ""))
        elif t == "LATEX":
            # LaTeX display block. The entity data only carries an opaque
            # entityKey UUID — the actual formula source lives in the atomic
            # block's own `text` field, so it is read there in parse(), not here.
            ent[k] = ("LATEX", None)
        else:
            # Any other atomic entity type; rendered in the atomic-block branch
            # of parse() keyed on info[0]. Unknown types are loudly warned about
            # there, never silently dropped.
            ent[k] = (t, d)
    return ent


def escape_literal_angle_brackets(text):
    """Keep angle brackets from X plaintext visible after Markdown rendering.

    Draft.js block text is plain text: a source token such as ``<service>`` is
    displayed literally on X. In Markdown, however, CommonMark can reinterpret
    it as a raw HTML/custom-element tag, so the browser hides the tag name and
    leaves only surrounding text. Backslash-escape the delimiters so the
    rendered text stays source-faithful.

    Call this only for source text, never for HTML deliberately generated by
    this parser (for example ``<video>`` emitted for X media).
    """
    return text.replace("<", r"\<").replace(">", r"\>")


def escape_plain_inline_markdown(text):
    """Keep Draft.js plaintext literal when it is embedded in Markdown.

    Inline Markdown punctuation in X block text is ordinary visible text unless
    Draft.js supplies a matching entity/style range. Escape it before adding
    parser-generated wrappers so backticks, asterisks, underscores and brackets
    do not acquire formatting that the source article did not contain.
    """
    parts = re.split(r"(https?://[^\s]+)", text)
    escaped = []
    for index, part in enumerate(parts):
        if index % 2:
            escaped.append(part)
        else:
            part = re.sub(r"([\\`*_\[\]~])", r"\\\1", part)
            escaped.append(escape_literal_angle_brackets(part))
    return "".join(escaped)


def render_inline(block, ent):
    """Splice LINK/MEDIA/MARKDOWN entityRanges + Bold/Italic/Code styles into block text.

    Draft.js allows an entity range (notably LINK) and inline style ranges
    (Bold/Italic/Code) to cover the exact same source span. Render those from
    the ORIGINAL segment as one combined replacement, applying inline styles
    inside the link label, e.g. [*title*](url). Do not splice the same offset
    twice; after the first splice the original offsets no longer point at the
    same characters.
    """
    text = block.get("text", "")
    grouped = {}  # (offset, length) -> {entity: (...), styles: set()}
    raw_replacements = {}

    def protect_generated_raw(payload, source_length):
        """Hide generated Markdown while preserving Draft.js source offsets.

        A later, wider style range may contain an earlier protected range. The
        placeholder must therefore occupy the same number of characters as the
        source span; otherwise the later range's original offsets end too early.
        One private-use code point per replacement keeps tokens unique without
        introducing Markdown punctuation.
        """
        token_char = chr(0xF0000 + len(raw_replacements))
        token = token_char * max(1, source_length)
        raw_replacements[token] = payload
        return token

    def slot(off, ln):
        return grouped.setdefault((off, ln), {"entity": None, "styles": set()})

    for r in block.get("entityRanges", []):
        off, ln = r["offset"], r["length"]
        k = str(r.get("key"))
        info = ent.get(k, (None,))
        if info[0] == "LINK":
            slot(off, ln)["entity"] = ("link", info[1])
        elif info[0] == "MEDIA":
            # Inline media is rare; preserve historical behavior by rendering
            # each media item at the source range. Multiple items at the same
            # range are concatenated in source order.
            rendered = "".join(render_media_item(item) for item in info[1])
            slot(off, ln)["entity"] = ("raw", rendered)
        elif info[0] == "MARKDOWN":
            slot(off, ln)["entity"] = ("raw", f"\n{info[1]}\n")
    for r in block.get("inlineStyleRanges", []):
        st = r.get("style")
        if st in {"Bold", "Italic", "Code"}:
            slot(r["offset"], r["length"])["styles"].add(st)

    # apply descending by offset so earlier indices stay valid
    wraps = sorted(
        ((off, ln, payload["entity"], payload["styles"])
         for (off, ln), payload in grouped.items()),
        key=lambda w: w[0],
        reverse=True,
    )
    for off, ln, entity, styles in wraps:
        seg = text[off:off + ln]
        if entity and entity[0] == "raw":
            rep = protect_generated_raw(entity[1], len(seg))
        else:
            # Markdown emphasis/link delimiters cannot safely span a Draft.js
            # newline when the range starts/ends on that newline. Render each
            # visible line independently, leaving newlines and boundary spaces
            # outside wrappers. This preserves the source style without emitting
            # invalid forms such as `**  \nThen...` or `System Prompt\n**Body`.
            rendered_lines = []
            source_lines = seg.split("\n")
            for line_index, source_line in enumerate(source_lines):
                lead = source_line[: len(source_line) - len(source_line.lstrip(" "))]
                trail = source_line[len(source_line.rstrip(" ")):]
                core_end = len(source_line) - len(trail) if trail else len(source_line)
                core = source_line[len(lead):core_end]
                if not core:
                    rendered_lines.append(source_line)
                    continue

                # A Draft.js emphasis range can end in punctuation immediately
                # before the next source word, e.g. bold("label -") + "checks".
                # CommonMark cannot close `**`/`*` there because punctuation on
                # the left and an alphanumeric on the right make the delimiter
                # non-right-flanking. Move only that trailing separator run
                # outside the wrapper. Visible source text and offsets stay
                # equivalent; only the Markdown boundary changes.
                boundary_tail = ""
                next_char = text[off + ln:off + ln + 1] if line_index == len(source_lines) - 1 else ""
                if ({"Bold", "Italic"} & styles) and next_char and re.match(r"\w", next_char):
                    match = re.search(r"([ \t]*[^\w\s]+)$", core)
                    if match:
                        boundary_tail = match.group(1)
                        core = core[:-len(boundary_tail)]
                if not core:
                    rendered_lines.append(source_line)
                    continue

                rendered = escape_plain_inline_markdown(core)
                # Apply inline code innermost, then bold, then italic. Keep the
                # link wrapper outermost, so LINK + Italic becomes [*text*](url).
                if "Code" in styles:
                    rendered = f"`{rendered}`"
                if "Bold" in styles:
                    rendered = f"**{rendered}**"
                if "Italic" in styles:
                    rendered = f"*{rendered}*"
                if entity and entity[0] == "link":
                    rendered = f"[{rendered}]({entity[1]})"
                rendered_lines.append(
                    lead + protect_generated_raw(rendered, len(core)) + boundary_tail + trail
                )
            rep = "\n".join(rendered_lines)
        text = text[:off] + rep + text[off + ln:]
    text = escape_plain_inline_markdown(text)
    # Nested/overlapping Draft.js styles can make a later protected payload
    # contain an earlier token. Restore newest tokens first so every nested
    # placeholder is present when its own replacement is applied.
    for token, payload in reversed(list(raw_replacements.items())):
        text = text.replace(token, payload)
    # Draft.js may leave U+FFFC OBJECT REPLACEMENT CHARACTER in an ordinary
    # text block even when no entity range covers it. It is an editor-internal
    # placeholder, not visible article content. Remove it only after every
    # entity/style range has been rendered so source offsets remain intact.
    text = text.replace("\uFFFC", "")
    return text


BLOCK_PREFIX = {
    "header-one": "# ",
    "header-two": "## ",
    "header-three": "### ",
    "unordered-list-item": "- ",
}


_ATX_RE = re.compile(r"#{1,6}(?:\s|$)")
_BULLET_RE = re.compile(r"[-*+](?:\s|$)")
_ORDERED_RE = re.compile(r"(\d{1,9})([.)])(?:\s|$)")
_FENCE_RE = re.compile(r"(?:```|~~~)")
_TBREAK_RE = re.compile(r"(?:-[ \t]*){3,}$|(?:\*[ \t]*){3,}$|(?:_[ \t]*){3,}$")


def escape_leading_block_marker(line):
    """Escape a leading CommonMark block-construct trigger in literal prose.

    X stores headings, lists and code as their own block *types*, so when a
    marker that would start markdown structure appears at the beginning of a
    literal text block, it should be rendered as the character the author typed.
    This applies both inside blockquotes and in plain `unstyled` paragraphs.
    Examples: a `#` used as a Python comment, a signature line like `- BB`, or
    a quoted `>`. Without escaping, CommonMark re-reads the leading marker as
    structure and corrupts the source semantics (e.g. `- BB` becomes a list
    item, or `> # Generic...` becomes an <h1> nested in a blockquote).

    Backslash-escaping the trigger makes CommonMark treat it as a literal
    character, which is what the source actually contains. Only the leading
    marker is touched, and only when it would genuinely start a block construct
    (e.g. `#` must be followed by space/EOL, a bullet by space) -- inline
    `#hashtag`, `a-b`, `3.14` etc. are left alone.
    """
    stripped = line.lstrip(" ")
    indent = line[: len(line) - len(stripped)]
    # Ordered list: the delimiter (. or )) triggers it, so escape that, not [0].
    m = _ORDERED_RE.match(stripped)
    if m:
        return indent + m.group(1) + "\\" + m.group(2) + stripped[m.end(2):]
    # Everything else triggers from position 0; a single leading backslash
    # neutralizes it and renders as the literal character.
    if (
        _ATX_RE.match(stripped)
        or _BULLET_RE.match(stripped)
        or _FENCE_RE.match(stripped)
        or _TBREAK_RE.match(stripped)
        or stripped.startswith(">")
    ):
        return indent + "\\" + stripped
    return line


def escape_plain_paragraph_marker(line):
    """Escape leading block markers in plain `unstyled` prose.

    Draft.js block identity is authoritative: only `ordered-list-item` blocks
    may become Markdown ordered lists. An `unstyled` block beginning with `1.`
    or `1)` is literal paragraph text (often a numbered subsection heading), so
    allowing CommonMark to reinterpret it changes the source structure. Use the
    same marker escaping as other literal prose while leaving inline values such
    as `3.14` untouched.
    """
    return escape_leading_block_marker(line)


def render_blockquote(txt):
    """Render a Draft.js blockquote block as markdown.

    Blockquotes are line-level markdown: every rendered line must carry `>`.
    A single `"> " + txt` prefix breaks when X stores leading/newlines inside
    the block text, producing an empty quote followed by a normal paragraph.

    Each line is also run through escape_leading_block_marker so that literal
    leading markers in the quoted prose (`#`, `-`, `1.`, ```` ``` ````, `>`,
    thematic breaks) are not re-interpreted as nested block structure once the
    `> ` prefix is added. See that helper for the rationale.

    Newlines INSIDE a blockquote block are authored linebreaks (X stores a
    multi-line quote as one block with `\\n` separators, e.g. a Prompt line, an
    Output line and a comment line). CommonMark would fold a bare `\\n` into a
    single space (soft break), collapsing the lines into one. To preserve the
    author's line structure we append a backslash hard-break to every non-last
    line of a run of non-empty lines; a blank line (`>` only) stays a paragraph
    separator, and the final line gets no trailing `\\` (a dangling backslash at
    a paragraph end would render as a literal character).
    """
    txt = txt.strip("\n")
    lines = txt.split("\n")
    out = []
    for i, line in enumerate(lines):
        if not line:
            out.append(">")
            continue
        rendered = escape_leading_block_marker(line)
        # Hard break only when the next line continues the same paragraph
        # (i.e. it exists and is non-empty). Otherwise leave the line as-is.
        if i + 1 < len(lines) and lines[i + 1]:
            rendered += "\\"
        out.append("> " + rendered)
    return "\n".join(out)


def render_media_item(item):
    """Render one X media entity as markdown content.

    Static images use markdown image syntax. X GIF/video resources are supplied
    as MP4 URLs, so preserve the playable source in-place with a small HTML
    video tag (valid inside markdown) rather than replacing it with a preview
    still image.
    """
    if not item:
        return ""
    kind = item.get("kind")
    url = item.get("url")
    if not url:
        return ""
    if kind == "image":
        return f"![]({url})"
    if kind == "gif":
        return f'<video autoplay loop muted playsinline src="{url}"></video>'
    if kind == "video":
        return f'<video controls src="{url}"></video>'
    return url


def render_tweet_embed(tweet_id):
    """Render a TWEET entity using the shared external-embed protocol.

    The source payload only provides a tweet ID. Accept digits only, then build
    the handle-independent fallback URL from that validated ID. The Markdown
    contains no iframe, script, runtime mount node, or renderer-specific state;
    protocol-aware consumers may progressively enhance it while every HTML-
    capable Markdown renderer still exposes the original link.
    """
    tweet_id = str(tweet_id or "")
    if not TWEET_ID_RE.fullmatch(tweet_id):
        return None
    url = f"https://x.com/i/status/{tweet_id}"
    return (
        '<figure class="external-embed" data-embed-provider="x" '
        f'data-embed-id="{tweet_id}">\n'
        f'  <a href="{url}">{url}</a>\n'
        "</figure>"
    )


def parse(path):
    with open(path) as f:
        data = json.load(f)
    tweet = data["tweet"]
    article = tweet.get("article")
    if not article:
        sys.exit("No article in tweet — this is a plain tweet, use Jina instead.")

    mid2url = build_media_map(article.get("media_entities", []))
    ent = build_entity_map(article["content"]["entityMap"], mid2url)
    blocks = article["content"]["blocks"]

    # audit counters: how many of each atomic entity type we rendered, plus any
    # block/inline types encountered. Used by --audit and to surface drops.
    audit = {
        "atomic": Counter(),       # MEDIA / MARKDOWN / DIVIDER / <unknown>
        "block_types": Counter(),  # every block 'type'
        "inline": Counter(),       # Bold / Italic / Code
        "images": 0,
        "gifs": 0,
        "videos": 0,
        "code_fences": 0,          # number of ``` fence PAIRS emitted
        "dividers": 0,
        "latex": 0,                # number of $$...$$ display-math blocks emitted
        "warnings": [],
    }

    lines = []
    ordered_n = 0
    for b in blocks:
        bt = b.get("type")
        audit["block_types"][bt] += 1
        for r in b.get("inlineStyleRanges", []):
            audit["inline"][r.get("style")] += 1
        if bt == "atomic":
            # Atomic blocks carry one of: MARKDOWN (code/formatted block),
            # MEDIA (image/video), or DIVIDER (horizontal rule '---'). Any other
            # type is WARNED about (never silently dropped) so a new X Article
            # construct surfaces instead of vanishing — this script has twice
            # silently dropped atomic types (MARKDOWN, then DIVIDER).
            rendered = False
            for r in b.get("entityRanges", []):
                k = str(r.get("key"))
                info = ent.get(k, (None,))
                etype = info[0]
                if etype == "MARKDOWN":
                    lines.append(info[1])
                    audit["atomic"]["MARKDOWN"] += 1
                    audit["code_fences"] += info[1].count("```") // 2
                    rendered = True
                    break
                if etype == "MEDIA":
                    emitted = 0
                    for item in info[1]:
                        rendered_media = render_media_item(item)
                        if rendered_media:
                            lines.append(rendered_media)
                            emitted += 1
                            if item.get("kind") == "image":
                                audit["images"] += 1
                            elif item.get("kind") == "gif":
                                audit["gifs"] += 1
                            elif item.get("kind") == "video":
                                audit["videos"] += 1
                    if not emitted:
                        msg = (f"WARNING: MEDIA entity key {k} had no renderable "
                               "image/gif/video URL — dropped.")
                        audit["warnings"].append(msg)
                        print(msg, file=sys.stderr)
                    audit["atomic"]["MEDIA"] += 1
                    rendered = True
                    break
                if etype == "DIVIDER":
                    lines.append("---")
                    audit["atomic"]["DIVIDER"] += 1
                    audit["dividers"] += 1
                    rendered = True
                    break
                if etype == "TWEET":
                    # Preserve the source's embedded-post semantics while
                    # keeping a normal permalink as the no-JS fallback.
                    embed = render_tweet_embed(info[1])
                    if embed:
                        lines.append(embed)
                    else:
                        msg = (f"WARNING: TWEET entity key {k} has invalid or "
                               f"missing tweetId {info[1]!r} — dropped.")
                        audit["warnings"].append(msg)
                        print(msg, file=sys.stderr)
                    audit["atomic"]["TWEET"] += 1
                    rendered = True
                    break
                if etype == "LINK":
                    # Some fxtwitter payloads emit standalone link cards as
                    # atomic LINK blocks whose block text is only a placeholder.
                    # Preserve the source URL as its own markdown line.
                    if info[1]:
                        lines.append(info[1])
                    audit["atomic"]["LINK"] += 1
                    rendered = True
                    break
                if etype == "LATEX":
                    # LaTeX display block. The formula source lives in the
                    # atomic block's own text field (the entity only holds an
                    # opaque UUID). Render as a $$...$$ display-math block,
                    # verbatim — no translation, like a code block.
                    latex_src = b.get("text", "").strip("\n")
                    lines.append(f"$$\n{latex_src}\n$$")
                    audit["atomic"]["LATEX"] += 1
                    audit["latex"] += 1
                    rendered = True
                    break
                if etype is not None and etype not in KNOWN_ATOMIC:
                    audit["atomic"][etype] += 1
                    msg = (f"WARNING: unhandled atomic entity type {etype!r} "
                           f"(entity key {k}) — rendered as nothing. Extend "
                           f"parse() to handle it.")
                    audit["warnings"].append(msg)
                    print(msg, file=sys.stderr)
                    rendered = True
                    break
            if not rendered:
                text = b.get("text", "")
                if text.strip():
                    # Some X Articles contain atomic blocks with no entityRanges
                    # but meaningful markdown/plain text in the block body. This
                    # is source content, not an unknown entity type; preserve it
                    # verbatim instead of dropping it.
                    lines.append(escape_literal_angle_brackets(text.strip("\n")))
                    audit["atomic"]["TEXT"] += 1
                    rendered = True
                elif not b.get("entityRanges") and not b.get("data"):
                    # Draft.js may leave a completely empty atomic spacer
                    # between two real media/entity blocks. It has no visible
                    # source content and no entity to resolve, so account for it
                    # explicitly instead of reporting a dropped-content warning.
                    audit["atomic"]["EMPTY"] += 1
                    rendered = True
            if not rendered:
                msg = "WARNING: atomic block with no resolvable entity — dropped."
                audit["warnings"].append(msg)
                print(msg, file=sys.stderr)
            ordered_n = 0
            continue
        if bt == "code-block":
            lines.append("```\n" + b.get("text", "") + "\n```")
            audit["code_fences"] += 1
            ordered_n = 0
            continue
        txt = render_inline(b, ent)
        if bt == "ordered-list-item":
            ordered_n += 1
            lines.append(f"{ordered_n}. {txt}")
            continue
        ordered_n = 0
        if bt == "blockquote":
            lines.append(render_blockquote(txt))
            continue
        prefix = BLOCK_PREFIX.get(bt, "")
        if not prefix:
            # Plain text from X can still begin with characters that CommonMark
            # would parse as block structure (`- BB` signatures, `#` comments,
            # fences). X would have used a list/header/code block type if
            # structure was intended, so escape only the leading trigger here.
            #
            # A newline INSIDE one Draft.js block is a visible line break, not a
            # boundary between blocks. CommonMark treats a bare newline inside a
            # paragraph as a soft break and may collapse it to a space in HTML.
            # Emit the standard two-space hard-break marker so one unstyled X
            # block remains one paragraph while preserving its visible lines.
            # Block separators already provide the vertical space around a
            # paragraph. Outer newlines in Draft.js are editor artifacts and
            # otherwise become empty hard-break lines in Markdown.
            txt = txt.strip("\n")
            txt = "  \n".join(escape_plain_paragraph_marker(line) for line in txt.split("\n"))
        lines.append(prefix + txt)

    # join: blank line between blocks, but consecutive list items stay tight
    out = []
    prev_list = False
    for ln in lines:
        is_list = ln.startswith("- ") or bool(_ORDERED_RE.match(ln))
        if out:
            if is_list and prev_list:
                pass
            else:
                out.append("")
        out.append(ln)
        prev_list = is_list
    body = "\n".join(out)

    cover = ""
    cm = article.get("cover_media", {})
    if cm:
        cover = cm.get("media_info", {}).get("original_img_url", "")

    title = (article.get("title", "") or "").strip()

    # Standard body header: cover image (if any) + H1 title, prepended to the
    # content. Rationale (self-contained, no downstream assumptions):
    #   - This file is a COMPLETE self-contained article. A complete article
    #     includes its hero/cover image and its title as part of the content
    #     itself — they are not render-time decoration. So the cover `![](url)`
    #     and the `# title` H1 live in the body.
    #   - The frontmatter `title` is a metadata mirror of the same title; the
    #     in-body `# title` is the canonical title of the document and also a
    #     graceful fallback for anyone reading the raw markdown.
    header_lines = []
    if cover:
        header_lines.append(f"![]({cover})")
        audit["images"] += 1
    if title:
        header_lines.append(f"# {escape_literal_angle_brackets(title)}")
    if header_lines:
        body = "\n\n".join(header_lines) + "\n\n" + body

    author = tweet.get("author", {})
    fm = {
        "title": title,
        "author": f"{author.get('name')} (@{author.get('screen_name')})",
        "source_url": tweet.get("url"),
        "published_at": article.get("created_at"),
        "cover_image": cover,
    }
    return {"frontmatter": fm, "body": body, "audit": audit}


def emit_markdown(result):
    fm = result["frontmatter"]
    print(f"<!-- title: {fm['title']} -->")
    print(f"<!-- author: {fm['author']} -->")
    print(f"<!-- source_url: {fm['source_url']} -->")
    print(f"<!-- published_at: {fm['published_at']} -->")
    print(f"<!-- cover_image: {fm['cover_image']} -->")
    print("<!-- BODY -->")
    print()
    print(result["body"])


def emit_en(result):
    """Emit a complete, ready-to-write .en.md to stdout: 8-field YAML
    frontmatter + body (cover + H1 + content). One step, no hand assembly.

    - All values are emitted via json.dumps (a JSON string is a valid YAML
      double-quoted scalar). This makes the unquoted-colon frontmatter wipe
      (pitfall #0) structurally impossible, and survives a '"' inside a title.
    - The body is the SAME string as plain parse output, so running
      `--check` on the written file passes end-to-end — byte-identity is no
      longer contingent on getting a manual splice/transcribe right.
    - fetched_at / updated_at default to the precise processing instant in
      ISO 8601 UTC (we know it to the second, so we record it to the second);
      language is 'en' and review_status 'source-checked' per the skill's
      frontmatter spec. cover_image is intentionally NOT emitted (dead field;
      the body ![](url) is the canonical hero image)."""
    import datetime
    fm = result["frontmatter"]
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    fields = [
        ("title", fm.get("title") or ""),
        ("author", fm.get("author") or ""),
        ("source_url", fm.get("source_url") or ""),
        ("published_at", fm.get("published_at") or ""),
        ("fetched_at", now),
        ("updated_at", now),
        ("language", "en"),
        ("review_status", "source-checked"),
    ]
    print("---")
    for k, v in fields:
        print(f"{k}: {json.dumps(v, ensure_ascii=False)}")
    print("---")
    print()
    print(result["body"])


def emit_audit(result):
    """Print the structural fingerprint to stdout. These numbers are the
    EXPECTED counts the .en.md and .zh.md must both match."""
    a = result["audit"]
    print("=== X Article structure audit ===")
    print(f"block types : {dict(a['block_types'])}")
    print(f"atomic split: {dict(a['atomic'])}  (all accounted atomic types should sum to all atomic blocks)")
    print(f"inline      : {dict(a['inline'])}")
    print("--- expected counts in .en.md / .zh.md body ---")
    print(f"images  (![]) : {a['images']}")
    print(f"gifs    (<video>) : {a['gifs']}")
    print(f"videos  (<video>) : {a['videos']}")
    print(f"code fences (``` pairs) : {a['code_fences']}")
    print(f"dividers (^---$) : {a['dividers']}")
    print(f"latex ($$ blocks) : {a['latex']}")
    if a["warnings"]:
        print("--- WARNINGS ---")
        for w in a["warnings"]:
            print(w)
        return 1
    print("no warnings — every atomic block accounted for")
    return 0


def check_byte_identity(result, en_path):
    """Confirm an existing .en.md body is byte-identical to the parser output.
    The only permitted difference is the frontmatter (HTML comment -> YAML)."""
    text = open(en_path, encoding="utf-8").read()
    parts = text.split("---\n", 2)
    if len(parts) < 3:
        print(f"FAIL: {en_path} has no YAML frontmatter delimited by '---'", file=sys.stderr)
        return 1
    en_body = parts[2].lstrip("\n").rstrip("\n")
    parsed_body = result["body"].lstrip("\n").rstrip("\n")
    if en_body == parsed_body:
        print(f"PASS: {en_path} body is byte-identical to parser output")
        return 0
    # find first divergence for a useful error
    import difflib
    diff = list(difflib.unified_diff(
        parsed_body.splitlines(), en_body.splitlines(),
        fromfile="parser_output", tofile=en_path, lineterm="", n=2))
    print("FAIL: .en.md body diverges from parser output:", file=sys.stderr)
    print("\n".join(diff[:40]), file=sys.stderr)
    return 1


def main():
    ap = argparse.ArgumentParser(
        description="Parse fxtwitter X Article JSON into clean markdown.",
        epilog="Exit codes: 0 ok, 1 warnings or byte-identity mismatch.",
    )
    ap.add_argument("json_path", help="fxtwitter response JSON (curl https://api.fxtwitter.com/<user>/status/<id>)")
    ap.add_argument("--audit", action="store_true",
                    help="print structural fingerprint (atomic split, expected image/fence/divider counts) instead of markdown; exit 1 if any atomic type was unhandled")
    ap.add_argument("--check", metavar="EN_MD",
                    help="verify an existing .en.md body is byte-identical to the parser output (only frontmatter may differ)")
    ap.add_argument("--emit-en", action="store_true",
                    help="emit a complete ready-to-write .en.md (8-field YAML frontmatter + body) to stdout; replaces hand-assembling frontmatter. Pipe to $DIR/$SLUG.en.md, then --check it.")
    args = ap.parse_args()

    result = parse(args.json_path)

    if args.audit:
        return emit_audit(result)
    if args.check:
        return check_byte_identity(result, args.check)
    if args.emit_en:
        emit_en(result)
        a = result["audit"]
        print(f"[audit] atomic={dict(a['atomic'])} images={a['images']} "
              f"gifs={a['gifs']} videos={a['videos']} "
              f"code_fences={a['code_fences']} dividers={a['dividers']} "
              f"warnings={len(a['warnings'])}", file=sys.stderr)
        return 1 if a["warnings"] else 0

    # default: emit markdown, but still surface a stderr audit line so drops
    # are never invisible even in the normal path.
    a = result["audit"]
    print(f"[audit] atomic={dict(a['atomic'])} images={a['images']} "
          f"gifs={a['gifs']} videos={a['videos']} "
          f"code_fences={a['code_fences']} dividers={a['dividers']} "
          f"warnings={len(a['warnings'])}", file=sys.stderr)
    emit_markdown(result)
    return 1 if a["warnings"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
