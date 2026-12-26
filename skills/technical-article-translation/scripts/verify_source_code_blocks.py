#!/usr/bin/env python3
"""Verify code blocks across source HTML, English Markdown, and Chinese Markdown.

Pure Python standard library (no BeautifulSoup needed). Supports both generic
<pre><code> blocks and syntax-highlighted line spans (span.code-line and
Shiki/Astro span.line), catching token-splitting bugs where EN and ZH match
each other but both diverge from the source HTML.

Exit codes: 0 exact match, 1 mismatch, 2 unreadable file.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Iterable, Optional


@dataclass(frozen=True)
class CodeBlock:
    lang: str
    text: str


def normalize_lang(lang: Optional[str]) -> str:
    value = (lang or "").strip().lower()
    if not value or value == "plaintext":
        return "text"
    return value


class _PreCodeExtractor(HTMLParser):
    """Extract <pre> code blocks while preserving span.code-line / span.line boundaries."""

    LINE_SPAN_CLASSES = {"code-line", "line"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[CodeBlock] = []
        self._in_pre = False
        self._pre_depth = 0
        self._lang = "text"
        self._raw_parts: list[str] = []
        self._line_spans: list[str] = []
        self._line_span_depth = 0
        self._current_line_parts: list[str] = []

    def _lang_from_attrs(self, attr: dict[str, str]) -> Optional[str]:
        if attr.get("data-language"):
            return attr["data-language"]
        for cls in (attr.get("class") or "").split():
            if cls.startswith("language-"):
                return cls.split("language-", 1)[1]
        return None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        tag = tag.lower()
        attr = {k.lower(): (v or "") for k, v in attrs}
        if tag == "pre" and not self._in_pre:
            self._in_pre = True
            self._pre_depth = 1
            self._lang = normalize_lang(self._lang_from_attrs(attr))
            self._raw_parts = []
            self._line_spans = []
            self._line_span_depth = 0
            self._current_line_parts = []
            return
        if not self._in_pre:
            return

        self._pre_depth += 1
        if tag == "code" and self._lang == "text":
            found = self._lang_from_attrs(attr)
            if found:
                self._lang = normalize_lang(found)

        if tag == "span":
            classes = set((attr.get("class") or "").split())
            if self._line_span_depth > 0:
                self._line_span_depth += 1
            elif classes & self.LINE_SPAN_CLASSES:
                self._line_span_depth = 1
                self._current_line_parts = []
        elif tag == "br":
            if self._line_span_depth > 0:
                self._current_line_parts.append("\n")
            self._raw_parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if not self._in_pre:
            return
        tag = tag.lower()
        if tag == "span" and self._line_span_depth > 0:
            self._line_span_depth -= 1
            if self._line_span_depth == 0:
                self._line_spans.append("".join(self._current_line_parts).rstrip("\n"))
                self._current_line_parts = []

        self._pre_depth -= 1
        if tag == "pre" and self._pre_depth <= 0:
            if self._line_spans:
                text = "\n".join(self._line_spans).rstrip("\n")
            else:
                text = "".join(self._raw_parts).rstrip("\n")
            self.blocks.append(CodeBlock(normalize_lang(self._lang), text))
            self._in_pre = False

    def handle_data(self, data: str) -> None:
        if not self._in_pre:
            return
        self._raw_parts.append(data)
        if self._line_span_depth > 0:
            self._current_line_parts.append(data)


def extract_html_code_blocks(html_path: Path) -> list[CodeBlock]:
    parser = _PreCodeExtractor()
    raw = html_path.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\r", "\n")
    parser.feed(raw)
    parser.close()
    return parser.blocks


FENCE_RE = re.compile(r"^```([^\n`]*)\n(.*?)\n```[ \t]*$", re.M | re.S)


def extract_markdown_code_blocks(md_path: Path) -> list[CodeBlock]:
    text = md_path.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\r", "\n")
    blocks: list[CodeBlock] = []
    for match in FENCE_RE.finditer(text):
        lang = normalize_lang(match.group(1))
        body = match.group(2).rstrip("\n")
        blocks.append(CodeBlock(lang, body))
    return blocks


def first_diff_line(a: str, b: str) -> str:
    a_lines = a.splitlines()
    b_lines = b.splitlines()
    for i in range(max(len(a_lines), len(b_lines))):
        av = a_lines[i] if i < len(a_lines) else "<missing>"
        bv = b_lines[i] if i < len(b_lines) else "<missing>"
        if av != bv:
            return f"line {i + 1}: expected {av!r}, got {bv!r}"
    if a != b:
        return "texts differ only in trailing newline/line ending"
    return "no diff"


def compare_pair(left_name: str, left: list[CodeBlock], right_name: str, right: list[CodeBlock]) -> list[str]:
    errors: list[str] = []
    if len(left) != len(right):
        errors.append(f"count mismatch: {left_name}={len(left)} {right_name}={len(right)}")
    for idx, (a, b) in enumerate(zip(left, right), start=1):
        if a.lang != b.lang:
            errors.append(f"block {idx} language mismatch: {left_name}={a.lang!r} {right_name}={b.lang!r}")
        if a.text != b.text:
            errors.append(
                f"block {idx} content mismatch: {left_name} vs {right_name}: {first_diff_line(a.text, b.text)}"
            )
    return errors


def langs(blocks: Iterable[CodeBlock]) -> list[str]:
    return [b.lang for b in blocks]


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Verify source HTML, .en.md, and .zh.md code blocks match exactly.",
        epilog="Exit codes: 0 exact match, 1 mismatch, 2 unreadable file.",
    )
    parser.add_argument("--html", required=True, type=Path, help="Source HTML file")
    parser.add_argument("--en", required=True, type=Path, help="English Markdown file")
    parser.add_argument("--zh", required=True, type=Path, help="Chinese Markdown file")
    parser.add_argument("--dump", action="store_true", help="Print extracted source code blocks")
    args = parser.parse_args()

    try:
        source = extract_html_code_blocks(args.html.expanduser())
        en = extract_markdown_code_blocks(args.en.expanduser())
        zh = extract_markdown_code_blocks(args.zh.expanduser())
    except (OSError, UnicodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    print(f"source code blocks: {len(source)} {langs(source)}")
    print(f"en code blocks:     {len(en)} {langs(en)}")
    print(f"zh code blocks:     {len(zh)} {langs(zh)}")

    errors = compare_pair("source", source, "en", en) + compare_pair("en", en, "zh", zh)

    if args.dump:
        for i, block in enumerate(source, start=1):
            print(f"\n--- source block {i} lang={block.lang} ---")
            print(block.text)

    if errors:
        print("\nFAILED:", file=sys.stderr)
        for err in errors:
            print(f"- {err}", file=sys.stderr)
        return 1

    print("source/en/zh code blocks exact: True")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
