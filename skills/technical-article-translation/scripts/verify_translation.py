#!/usr/bin/env python3
"""Deterministic verification for translated Markdown files (single & EN/ZH paired).

Per-file checks (run on every file):
- YAML frontmatter closes cleanly and parses (stdlib fallback when PyYAML is absent)
- Fenced code blocks are balanced
- Suspicious broken image syntax (`[](` without leading `!`)
- ASCII punctuation or straight quotes hugging CJK prose (skips frontmatter,
  fenced code, inline code, image lines, and link/URL syntax)

Paired EN/ZH checks (auto-run when <slug>.zh.md has a sibling <slug>.en.md, or
explicitly via `--pair <en.md> <zh.md>`):
- Ordered structural skeleton (headings, images, dividers, blockquotes, code fences)
- Fenced code blocks byte-identical (language, content, order)
- Image URLs byte-identical and in the same order
- Videos, headings by level, list items, table separators, hard breaks, paragraph blocks
- Inline code spans identical in content, case, and order
- External embed protocol (`<figure class="external-embed" ...>`) valid and mirrored
- Markdown URL multiset identical
- Emphasis counts (strong/italic) reported as warnings unless `--strict-emphasis`

Optional:
- `--check-links`: smoke-test external URLs via curl (HTTP 999 noted as anti-bot warning)

Exit codes: 0 passed, 1 verification issues found, 2 invalid args or unreadable file.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from typing import Optional

CJK = r"\u4e00-\u9fff"
ASCII_PUNCT = r",;:!?()"

FENCE_RE = re.compile(r"^```([^\n]*)\n(.*?)^```[ \t]*$", re.MULTILINE | re.DOTALL)
EXTERNAL_EMBED_PROVIDER_RE = re.compile(r"^[a-z][a-z0-9-]*$")
SUPPORTED_EXTERNAL_EMBED_PROVIDERS = {"x"}

SKELETON_RE = [
    (re.compile(r"^(#{1,6})\s"), lambda m: "H" + str(len(m.group(1)))),
    (re.compile(r"^!\["), lambda m: "IMG"),
    (re.compile(r"^---\s*$"), lambda m: "HR"),
    (re.compile(r"^>\s"), lambda m: "QUOTE"),
    (re.compile(r"^```"), lambda m: "FENCE"),
]


# ---------------------------------------------------------------- parsing helpers

def split_frontmatter_lines(lines: list[str]) -> tuple[Optional[list[str]], list[str], int]:
    """Return (frontmatter_lines_or_None, body_lines, body_start_lineno)."""
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                return lines[1:i], lines[i + 1 :], i + 2
        raise ValueError("opening YAML frontmatter has no closing '---'")
    return None, lines, 1


def body_without_frontmatter(text: str) -> str:
    _, body_lines, _ = split_frontmatter_lines(text.splitlines(keepends=True))
    return "".join(body_lines)


def validate_frontmatter(path: Path, text: str) -> Optional[str]:
    if not text.startswith("---\n") and not text.startswith("---\r\n"):
        return None
    lines = text.splitlines()
    try:
        fm_lines, _, _ = split_frontmatter_lines(lines)
    except ValueError as exc:
        return str(exc)
    if fm_lines is None:
        return None
    fm_text = "\n".join(fm_lines)
    try:
        import yaml  # type: ignore[import-untyped]
    except ImportError:
        # Lightweight stdlib check: catch unquoted ': ' inside simple scalar values.
        for offset, raw in enumerate(fm_lines, start=2):
            stripped = raw.strip()
            if not stripped or stripped.startswith("#") or stripped.startswith("-"):
                continue
            if ":" not in raw:
                return f"frontmatter line {offset} has no key: value separator: {raw!r}"
            _, val = raw.split(":", 1)
            val = val.strip()
            if val and not (val.startswith('"') or val.startswith("'") or val.startswith("[") or val.startswith("{")):
                if ": " in val:
                    return (
                        f"frontmatter line {offset} has unquoted ': ' in value (wrap in double quotes): {raw!r}"
                    )
        return None
    try:
        parsed = yaml.safe_load(fm_text)
        if parsed is not None and not isinstance(parsed, dict):
            return "YAML frontmatter must be a mapping"
        return None
    except Exception as exc:  # noqa: BLE001
        return f"YAML frontmatter failed to parse ({exc})"


def prose_lines(text: str):
    lines = text.splitlines()
    _, body_lines, start = split_frontmatter_lines(lines)
    in_code = False
    for idx, line in enumerate(body_lines, start):
        if line.startswith("```"):
            in_code = not in_code
            continue
        if in_code or line.lstrip().startswith("!["):
            continue
        s = re.sub(r"`[^`]*`", "", line)
        s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)
        s = re.sub(r"https?://[^\s)]+", "", s)
        yield idx, line, s


def code_blocks(body: str) -> list[tuple[str, str]]:
    return [(m.group(1).strip(), m.group(2)) for m in FENCE_RE.finditer(body)]


def mask_code(body: str) -> str:
    return FENCE_RE.sub("\n[CODE_BLOCK]\n", body)


def skeleton(body: str) -> list[str]:
    out: list[str] = []
    in_code = False
    for line in body.splitlines():
        s = line.strip()
        if s.startswith("```"):
            out.append("FENCE")
            in_code = not in_code
            continue
        if in_code:
            continue
        for rx, fn in SKELETON_RE:
            m = rx.match(s)
            if m:
                out.append(fn(m))
                break
    return out


def image_urls(body: str) -> list[str]:
    return re.findall(r"!\[[^\]]*\]\(([^)]*)\)", mask_code(body))


def markdown_urls(visible: str) -> Counter[str]:
    return Counter(re.findall(r"!?\[[^\]]*\]\(([^\s)]+)(?:\s+['\"][^'\"]*['\"])?\)", visible))


class ExternalEmbedParser(HTMLParser):
    """Extract declarative external-embed identity while ignoring translatable anchor labels."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.current: Optional[dict[str, str]] = None
        self.embeds: list[tuple[str, str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        attr = {key: value or "" for key, value in attrs}
        if tag == "figure" and "external-embed" in attr.get("class", "").split():
            self.current = {
                "provider": attr.get("data-embed-provider", ""),
                "id": attr.get("data-embed-id", ""),
                "href": "",
            }
        elif tag == "a" and self.current is not None and not self.current["href"]:
            self.current["href"] = attr.get("href", "")

    def handle_endtag(self, tag: str) -> None:
        if tag == "figure" and self.current is not None:
            self.embeds.append((self.current["provider"], self.current["id"], self.current["href"]))
            self.current = None


def external_embeds(visible: str) -> tuple[tuple[str, str, str], ...]:
    parser = ExternalEmbedParser()
    parser.feed(visible)
    return tuple(parser.embeds)


def external_embed_failures(label: str, embeds: tuple[tuple[str, str, str], ...]) -> list[str]:
    failures = []
    for index, (provider, resource_id, href) in enumerate(embeds, start=1):
        if not provider or not resource_id or not href:
            failures.append(f"{label} external embed {index} lacks provider, id, or fallback href")
            continue
        if not EXTERNAL_EMBED_PROVIDER_RE.fullmatch(provider):
            failures.append(f"{label} external embed {index} has invalid provider {provider!r}")
        if provider not in SUPPORTED_EXTERNAL_EMBED_PROVIDERS:
            failures.append(f"{label} external embed {index} uses unsupported provider {provider!r}")
        if not href.startswith("https://"):
            failures.append(f"{label} external embed {index} fallback href must use HTTPS")
        if provider == "x":
            expected = f"https://x.com/i/status/{resource_id}"
            if not resource_id.isdigit():
                failures.append(f"{label} external embed {index} has non-numeric X post id")
            if href != expected:
                failures.append(
                    f"{label} external embed {index} fallback href is {href!r}, expected {expected!r}"
                )
    return failures


def metrics(body: str) -> dict[str, object]:
    visible = mask_code(body)
    lines = visible.splitlines()
    return {
        "images": sum(bool(re.match(r"^\s*!\[[^\]]*\]\([^)]*\)\s*$", line)) for line in lines),
        "videos": len(re.findall(r"<video\b", visible, re.IGNORECASE)),
        "headings_by_level": tuple(
            sum(bool(re.match(rf"^{'#' * level}\s+", line)) for line in lines) for level in range(1, 7)
        ),
        "unordered_list_items": sum(bool(re.match(r"^\s*[-+*]\s+", line)) for line in lines),
        "ordered_list_items": sum(bool(re.match(r"^\s*\d+[.)]\s+", line)) for line in lines),
        "blockquote_lines": sum(bool(re.match(r"^\s*>\s?", line)) for line in lines),
        "table_separator_lines": sum(
            bool(re.match(r"^\s*\|?\s*:?-{3,}:?(?:\s*\|\s*:?-{3,}:?)+\s*\|?\s*$", line)) for line in lines
        ),
        "dividers": sum(bool(re.match(r"^\s*(?:---+|___+|\*\*\*+)\s*$", line)) for line in lines),
        "hard_break_lines": sum(line.endswith("  ") for line in lines),
        "blank_line_blocks": len([part for part in re.split(r"\n\s*\n", visible) if part.strip()]),
        "inline_code_spans": tuple(re.findall(r"(?<!\\)`([^`\n]+?)(?<!\\)`", visible)),
        "external_embeds": external_embeds(visible),
        "markdown_urls": markdown_urls(visible),
    }


def emphasis_metrics(body: str) -> dict[str, int]:
    visible = mask_code(body)
    return {
        "strong_spans": len(re.findall(r"(?<!\\)\*\*(?![\s*]).+?(?<![\s*])\*\*", visible)),
        "italic_spans": len(re.findall(r"(?<![\\*])\*(?![\s*]).+?(?<![\s*])\*(?!\*)", visible)),
    }


# ---------------------------------------------------------------- checks

def check_text(label: str, text: str, check_cjk_punct: bool = True) -> list[str]:
    issues: list[str] = []

    fm_err = validate_frontmatter(Path(label), text)
    if fm_err:
        issues.append(f"{label}: {fm_err}")
        return issues

    if "XARTICLERAW" in text or "\x00" in text or "\ufffc" in text:
        issues.append(
            f"{label}: leaked parser placeholder or object replacement char (XARTICLERAW / NUL / U+FFFC)"
        )

    if text.count("```") % 2:
        issues.append(f"{label}: fenced code blocks are unbalanced ({text.count('```')} fences)")

    for i, line in enumerate(text.splitlines(), 1):
        if "[](" in line and not line.lstrip().startswith("!["):
            issues.append(f"{label}:{i}: suspicious image syntax: {line}")

    if check_cjk_punct:
        for i, original, s in prose_lines(text):
            if re.search(rf"[{CJK}][{ASCII_PUNCT}]|[{ASCII_PUNCT}][{CJK}]", s):
                issues.append(f"{label}:{i}: ASCII punctuation near CJK: {original}")
            if re.search(rf"[{CJK}]\.(?=[{CJK}])", s):
                issues.append(f"{label}:{i}: ASCII dot between CJK: {original}")
            if re.search(rf"[{CJK}][\"']|[\"'][{CJK}]", s):
                issues.append(f"{label}:{i}: ASCII quote near CJK: {original}")

    return issues


def check_file(path: Path, check_cjk_punct: bool = True) -> list[str]:
    return check_text(str(path), path.read_text(encoding="utf-8"), check_cjk_punct=check_cjk_punct)


def check_pair_texts(
    en_name: str, en_text: str, zh_name: str, zh_text: str, strict_emphasis: bool = False
) -> tuple[list[str], list[str]]:
    """Compare EN and ZH Markdown texts. Returns (issues, warnings)."""
    issues: list[str] = []
    warnings: list[str] = []

    en_body = body_without_frontmatter(en_text)
    zh_body = body_without_frontmatter(zh_text)

    en_sk, zh_sk = skeleton(en_body), skeleton(zh_body)
    if en_sk != zh_sk:
        n = min(len(en_sk), len(zh_sk))
        pos = next((i for i in range(n) if en_sk[i] != zh_sk[i]), n)
        issues.append(
            f"{zh_name}: structure skeleton diverges from {en_name} at marker #{pos} "
            f"(en={len(en_sk)} zh={len(zh_sk)}); "
            f"en={en_sk[max(0, pos - 2):pos + 3]} vs zh={zh_sk[max(0, pos - 2):pos + 3]}"
        )

    en_code, zh_code = code_blocks(en_body), code_blocks(zh_body)
    if en_code != zh_code:
        if len(en_code) != len(zh_code):
            issues.append(f"{zh_name}: code block count differs from {en_name}: EN={len(en_code)} ZH={len(zh_code)}")
        else:
            for idx, ((el, ec), (zl, zc)) in enumerate(zip(en_code, zh_code), start=1):
                if el != zl:
                    issues.append(f"{zh_name}: code block #{idx} language differs: EN={el!r} ZH={zl!r}")
                elif ec != zc:
                    issues.append(f"{zh_name}: code block #{idx} content is not byte-identical to {en_name}")

    en_imgs, zh_imgs = image_urls(en_body), image_urls(zh_body)
    if en_imgs != zh_imgs:
        mismatch = next((f"{a!r} != {b!r}" for a, b in zip(en_imgs, zh_imgs) if a != b), "order/length")
        issues.append(
            f"{zh_name}: image URLs differ from {en_name}: EN={len(en_imgs)} ZH={len(zh_imgs)} ({mismatch})"
        )

    en_m = metrics(en_body)
    zh_m = metrics(zh_body)
    issues.extend(external_embed_failures("EN", en_m["external_embeds"]))  # type: ignore[arg-type]
    issues.extend(external_embed_failures("ZH", zh_m["external_embeds"]))  # type: ignore[arg-type]
    for key in en_m:
        if en_m[key] != zh_m[key]:
            issues.append(f"{zh_name}: {key} mismatch: EN={en_m[key]!r}, ZH={zh_m[key]!r}")

    en_em, zh_em = emphasis_metrics(en_body), emphasis_metrics(zh_body)
    for key in en_em:
        if en_em[key] != zh_em[key]:
            msg = f"{zh_name}: {key} differs: EN={en_em[key]}, ZH={zh_em[key]}"
            (issues if strict_emphasis else warnings).append(msg)

    return issues, warnings


def check_pair(en: Path, zh: Path, strict_emphasis: bool = False) -> tuple[list[str], list[str]]:
    return check_pair_texts(
        en.name, en.read_text(encoding="utf-8"), zh.name, zh.read_text(encoding="utf-8"),
        strict_emphasis=strict_emphasis,
    )


def extract_urls_from_text(text: str) -> list[str]:
    attr_urls = re.findall(r'''\b(?:href|src)=["'](https?://[^"']+)["']''', text)
    visible_text = re.sub(r"<[^>]*>", " ", text)
    found = {
        re.sub(r"[.,;:!?]+$", "", u)
        for u in attr_urls + re.findall(r"""https?://[^\s>)"'\]]+""", visible_text)
    }
    return sorted(found)


def extract_urls(paths: list[Path]) -> list[tuple[Path, str]]:
    out: list[tuple[Path, str]] = []
    for p in paths:
        for u in extract_urls_from_text(p.read_text(encoding="utf-8")):
            out.append((p, u))
    return out


def smoke_url(url: str) -> str:
    base = ["curl", "-L", "--max-time", "15", "--connect-timeout", "8", "-o", "/dev/null", "-s", "-w", "%{http_code}"]
    r = subprocess.run(base[:2] + ["-I"] + base[2:] + [url], text=True, capture_output=True)
    code = (r.stdout or "000").strip() or "000"
    if code in {"000", "403", "405"}:
        r = subprocess.run(base + [url], text=True, capture_output=True)
        code = (r.stdout or "000").strip() or "000"
    return code


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Verify translated Markdown quality gates (frontmatter, punctuation, EN/ZH mirror, optional links).",
        epilog="Exit codes: 0 passed, 1 verification issues found, 2 invalid args or unreadable file.",
    )
    parser.add_argument("files", nargs="*", type=Path, help="Markdown file(s) to check (auto-pairs .zh.md with sibling .en.md)")
    parser.add_argument(
        "--pair",
        nargs=2,
        metavar=("EN_MD", "ZH_MD"),
        type=Path,
        help="explicitly verify one EN/ZH pair (supports shell process substitution for range checks)",
    )
    parser.add_argument("--no-pair-check", action="store_true", help="skip automatic .zh.md vs .en.md mirror checks")
    parser.add_argument("--skip-punct", action="store_true", help="skip ASCII punctuation/quote near CJK checks (e.g. verbatim Chinese original)")
    parser.add_argument("--strict-emphasis", action="store_true", help="treat strong/italic span count differences as errors instead of warnings")
    parser.add_argument("--check-links", action="store_true", help="smoke-test external URLs with curl")
    args = parser.parse_args()

    if not args.files and not args.pair:
        parser.error("provide at least one file or --pair EN_MD ZH_MD")

    issues: list[str] = []
    warnings: list[str] = []
    link_texts: list[tuple[str, str]] = []

    try:
        if args.pair:
            en_path, zh_path = args.pair[0].expanduser(), args.pair[1].expanduser()
            en_text = en_path.read_text(encoding="utf-8")
            zh_text = zh_path.read_text(encoding="utf-8")
            issues.extend(check_text(str(en_path), en_text, check_cjk_punct=False))
            issues.extend(check_text(str(zh_path), zh_text, check_cjk_punct=not args.skip_punct))
            pair_issues, pair_warnings = check_pair_texts(
                en_path.name, en_text, zh_path.name, zh_text, strict_emphasis=args.strict_emphasis
            )
            issues.extend(pair_issues)
            warnings.extend(pair_warnings)
            link_texts.extend([(en_path.name, en_text), (zh_path.name, zh_text)])

        for raw_path in args.files:
            path = raw_path.expanduser()
            if not path.exists():
                print(f"ERROR: file not found: {path}", file=sys.stderr)
                return 2
            text = path.read_text(encoding="utf-8")
            issues.extend(check_text(str(path), text, check_cjk_punct=not args.skip_punct))
            link_texts.append((path.name, text))
            if not args.no_pair_check and path.name.endswith(".zh.md"):
                sibling_en = path.with_name(path.name.replace(".zh.md", ".en.md"))
                if sibling_en.exists():
                    en_text = sibling_en.read_text(encoding="utf-8")
                    issues.extend(check_text(str(sibling_en), en_text, check_cjk_punct=False))
                    pair_issues, pair_warnings = check_pair_texts(
                        sibling_en.name, en_text, path.name, text, strict_emphasis=args.strict_emphasis
                    )
                    issues.extend(pair_issues)
                    warnings.extend(pair_warnings)
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.check_links:
        for name, text in link_texts:
            for u in extract_urls_from_text(text):
                code = smoke_url(u)
                print(f"{code} {name} {u}")
                if code == "999":
                    warnings.append(f"{name}: HTTP 999 (likely anti-bot, e.g. LinkedIn): {u}")
                elif not (code.startswith("2") or code.startswith("3")):
                    issues.append(f"{name}: URL returned {code}: {u}")

    if warnings:
        print("WARNINGS:")
        for w in warnings:
            print(f"- {w}")

    if issues:
        print("ISSUES:")
        for issue in issues:
            print(f"- {issue}")
        return 1

    print("PASS: mechanical verification succeeded (remember: mechanical OK != translation quality OK; run prose review per references/translation-rules.md)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
