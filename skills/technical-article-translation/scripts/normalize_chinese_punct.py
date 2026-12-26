#!/usr/bin/env python3
"""Normalize half-width punctuation to full-width in a Chinese Markdown file.

Protects YAML frontmatter, fenced code blocks, inline code spans, Markdown
links/images, and bare URLs before normalizing prose punctuation inside
CJK-bearing paragraphs. Idempotent and safe to run repeatedly.

Exit codes: 0 clean or normalized, 1 changes needed (--check), 2 error.
"""

from __future__ import annotations

import argparse
import difflib
import re
import sys
from pathlib import Path

CJK = r"\u4e00-\u9fff\u3000-\u303f\uff00-\uffef"
CJK_RE = re.compile(f"[{CJK}]")

# Tokens that must NOT be touched, in match order.
PROTECTED_TOKEN = re.compile(
    r"""
    (?P<fence>```.*?```)                     # fenced code block
    | (?P<inline>`[^`\n]*`)                  # inline code
    | (?P<image>!\[[^\]]*\]\([^)]*\))        # image
    | (?P<link>\[[^\]]*\]\([^)]*\))          # link
    | (?P<url>https?://\S+)                  # bare URL
    """,
    re.DOTALL | re.VERBOSE,
)


def split_protected(text: str):
    """Yield (kind, chunk) where kind is 'plain' or 'protected'."""
    pos = 0
    for m in PROTECTED_TOKEN.finditer(text):
        if m.start() > pos:
            yield "plain", text[pos : m.start()]
        yield "protected", m.group(0)
        pos = m.end()
    if pos < len(text):
        yield "plain", text[pos:]


def normalize_plain(s: str) -> str:
    """Half-width -> full-width punct in CJK-bearing paragraphs."""
    paragraphs = s.split("\n\n")
    out = []
    for para in paragraphs:
        if not CJK_RE.search(para):
            out.append(para)
            continue

        # Pass 1: punct between word/CJK chars (no space)
        para = re.sub(r"(\w|[" + CJK + r"]),(\w|[" + CJK + r"])", r"\1，\2", para)
        para = re.sub(r"(\w|[" + CJK + r"]);(\w|[" + CJK + r"])", r"\1；\2", para)
        para = re.sub(r"(\w|[" + CJK + r"]):(\w|[" + CJK + r"])", r"\1：\2", para)
        para = re.sub(r"(\w|[" + CJK + r"])!(\w|[" + CJK + r"])", r"\1！\2", para)
        para = re.sub(r"(\w|[" + CJK + r"])\?(\w|[" + CJK + r"])", r"\1？\2", para)

        # Pass 2: punct between word/CJK and a space-prefixed word/CJK
        para = re.sub(r"(\w|[" + CJK + r"]), (\w|[" + CJK + r"])", r"\1，\2", para)
        para = re.sub(r"(\w|[" + CJK + r"]); (\w|[" + CJK + r"])", r"\1；\2", para)

        # Pass 3: punct adjacent to bold/italic markers in a CJK paragraph
        para = re.sub(r"(\*\*),(\s|[" + CJK + r"])", r"\1，\2", para)
        para = re.sub(r"(\*\*);(\s|[" + CJK + r"])", r"\1；\2", para)
        para = re.sub(r"(\w):\*\*", r"\1：**", para)

        # Pass 4: half-width parentheses surrounded by CJK
        para = re.sub(
            r"([" + CJK + r"])\(([^()]*?)\)([" + CJK + r"])",
            r"\1（\2）\3",
            para,
        )

        out.append(para)
    return "\n\n".join(out)


def split_frontmatter(text: str) -> tuple[str, str]:
    """Return (frontmatter_or_empty, body)."""
    if not text.startswith("---\n"):
        return "", text
    end = text.find("\n---\n", 4)
    if end == -1:
        return "", text
    return text[: end + 5], text[end + 5 :]


def normalize(text: str) -> str:
    fm, body = split_frontmatter(text)
    parts = []
    for kind, chunk in split_protected(body):
        parts.append(chunk if kind == "protected" else normalize_plain(chunk))
    return fm + "".join(parts)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Normalize half-width punctuation to full-width in Chinese Markdown prose.",
        epilog="Exit codes: 0 clean or normalized, 1 changes needed (--check), 2 error.",
    )
    parser.add_argument("files", nargs="+", type=Path, help="Chinese Markdown file(s)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry", action="store_true", help="print unified diff preview without writing")
    mode.add_argument("--check", action="store_true", help="exit 1 if any file would change")
    args = parser.parse_args()

    rc = 0
    for path in args.files:
        path = path.expanduser()
        if not path.is_file():
            print(f"error: file not found: {path}", file=sys.stderr)
            return 2
        original = path.read_text(encoding="utf-8")
        normalized = normalize(original)
        if original == normalized:
            print(f"clean: {path}")
            continue
        if args.check:
            print(f"would change: {path}")
            rc = 1
            continue
        if args.dry:
            diff = "".join(
                difflib.unified_diff(
                    original.splitlines(keepends=True),
                    normalized.splitlines(keepends=True),
                    fromfile=str(path),
                    tofile=f"{path} (normalized)",
                )
            )
            print(diff)
            continue
        path.write_text(normalized, encoding="utf-8")
        print(f"normalized: {path}")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
