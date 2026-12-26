#!/usr/bin/env python3
"""Regression tests for verify_translation.py, verify_source_code_blocks.py, and normalize_chinese_punct.py."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import normalize_chinese_punct  # noqa: E402
import verify_source_code_blocks  # noqa: E402
import verify_translation  # noqa: E402


class VerifyTranslationTests(unittest.TestCase):
    def test_external_embed_protocol_and_url_extraction(self) -> None:
        url = "https://x.com/i/status/2090546476464451907"
        en = (
            '<figure class="external-embed" data-embed-provider="x" data-embed-id="2090546476464451907">\n'
            f'  <a href="{url}">{url}</a>\n'
            "</figure>\n"
        )
        zh = en.replace(f">{url}</a>", ">在 X 上查看原帖</a>")
        self.assertEqual(verify_translation.external_embeds(en), verify_translation.external_embeds(zh))
        self.assertEqual(
            verify_translation.metrics(en)["external_embeds"],
            verify_translation.metrics(zh)["external_embeds"],
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "article.md"
            p.write_text(en, encoding="utf-8")
            self.assertEqual(verify_translation.extract_urls([p]), [(p, url)])

    def test_invalid_external_embeds_fail(self) -> None:
        self.assertEqual(
            len(verify_translation.external_embed_failures("EN", (("x", "abc", "https://example.com/bad"),))),
            2,
        )
        self.assertEqual(
            len(verify_translation.external_embed_failures("ZH", (("x", "", ""),))),
            1,
        )
        self.assertEqual(
            len(verify_translation.external_embed_failures("EN", (("youtube", "1", "https://example.com/1"),))),
            1,
        )

    def test_paired_verification_passes_and_catches_drift(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            en = root / "demo.en.md"
            zh = root / "demo.zh.md"
            en.write_text(
                '---\ntitle: "Demo"\nlanguage: "en"\n---\n\n'
                "# Demo\n\n"
                "See `config.json` in [docs](https://example.com/docs).\n\n"
                "![Diagram](https://example.com/a.png)\n\n"
                "```python\nprint('hi')\n```\n",
                encoding="utf-8",
            )
            zh.write_text(
                '---\ntitle: "示例"\nlanguage: "zh"\n---\n\n'
                "# 示例\n\n"
                "见[文档](https://example.com/docs)里的 `config.json`。\n\n"
                "![架构图](https://example.com/a.png)\n\n"
                "```python\nprint('hi')\n```\n",
                encoding="utf-8",
            )
            res = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS / "verify_translation.py"), str(zh)],
                capture_output=True, text=True,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

            # Translating code block or changing inline code breaks verification.
            zh.write_text(zh.read_text(encoding="utf-8").replace("print('hi')", "print('你好')"), encoding="utf-8")
            bad = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS / "verify_translation.py"), str(zh)],
                capture_output=True, text=True,
            )
            self.assertEqual(bad.returncode, 1)
            self.assertIn("not byte-identical", bad.stdout)

    def test_punct_check_skips_images_and_links_but_catches_ascii_punct_near_cjk(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "post.zh.md"
            p.write_text(
                '---\ntitle: "测试"\n---\n\n'
                "这是[链接](https://example.com)里的内容。\n\n"
                "![中文图片](https://example.com/pic.png)\n",
                encoding="utf-8",
            )
            self.assertEqual(verify_translation.check_file(p), [])

            p.write_text('---\ntitle: "测试"\n---\n\n这是英文逗号,不对。\n', encoding="utf-8")
            issues = verify_translation.check_file(p)
            self.assertTrue(any("ASCII punctuation near CJK" in i for i in issues))

    def test_emphasis_diff_is_warning_unless_strict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            en = root / "x.en.md"
            zh = root / "x.zh.md"
            en.write_text("Hello **wor**ld.\n", encoding="utf-8")
            zh.write_text("你好世界。\n", encoding="utf-8")
            issues, warnings = verify_translation.check_pair(en, zh, strict_emphasis=False)
            self.assertEqual(issues, [])
            self.assertTrue(any("strong_spans" in w for w in warnings))
            strict_issues, _ = verify_translation.check_pair(en, zh, strict_emphasis=True)
            self.assertTrue(any("strong_spans" in i for i in strict_issues))

    def test_unclosed_frontmatter_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "broken.zh.md"
            p.write_text("---\ntitle: broken\nbody without closing fence\n", encoding="utf-8")
            issues = verify_translation.check_file(p)
            self.assertTrue(any("closing '---'" in i for i in issues))

    def test_leaked_parser_placeholder_is_caught(self) -> None:
        issues = verify_translation.check_text("a.en.md", "Normal text \ufffc and XARTICLERAW1", check_cjk_punct=False)
        self.assertTrue(any("leaked parser placeholder" in i for i in issues))


class VerifySourceCodeBlocksTests(unittest.TestCase):
    def test_extracts_code_line_and_shiki_line_spans_without_splitting_tokens(self) -> None:
        html = (
            "<html><body>"
            '<pre><code class="code-highlight language-python">'
            '<span class="code-line"><span>async</span> <span>def</span> run():</span>'
            '<span class="code-line">    return 1</span>'
            "</code></pre>"
            '<pre data-language="plaintext"><code>'
            '<span class="line">echo hello</span>'
            '<span class="line">echo world</span>'
            "</code></pre>"
            '<pre class="w-code-block"><code class="language-yaml">'
            "<span>key</span><span>: value</span>"
            "</code></pre>"
            "</body></html>"
        )
        md = (
            "```python\nasync def run():\n    return 1\n```\n\n"
            "```text\necho hello\necho world\n```\n\n"
            "```yaml\nkey: value\n```\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            h = root / "src.html"
            en = root / "a.en.md"
            zh = root / "a.zh.md"
            h.write_text(html, encoding="utf-8")
            en.write_text(md, encoding="utf-8")
            zh.write_text(md, encoding="utf-8")

            blocks = verify_source_code_blocks.extract_html_code_blocks(h)
            self.assertEqual(len(blocks), 3)
            self.assertEqual(blocks[0].lang, "python")
            self.assertEqual(blocks[0].text, "async def run():\n    return 1")
            self.assertEqual(blocks[1].lang, "text")
            self.assertEqual(blocks[1].text, "echo hello\necho world")
            self.assertEqual(blocks[2].lang, "yaml")
            self.assertEqual(blocks[2].text, "key: value")

            res = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS / "verify_source_code_blocks.py"),
                 "--html", str(h), "--en", str(en), "--zh", str(zh)],
                capture_output=True, text=True,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


class NormalizePunctTests(unittest.TestCase):
    def test_normalizes_cjk_prose_while_protecting_code_links_numbers_and_times(self) -> None:
        raw = (
            '---\ntitle: "a: b, c"\n---\n\n'
            "这是测试,含 `a,b` 和 [链接](https://example.com/a,b) 以及说明(note)哦!\n\n"
            "20:05 UTC 转出 18,270 枚 BTC，按 1:1 核验。\n\n"
            "```python\nx = [1, 2]\n```\n\n"
            "![图](https://example.com/a.png)\n"
        )
        out = normalize_chinese_punct.normalize(raw)
        self.assertIn('title: "a: b, c"', out)
        self.assertIn("这是测试，含 `a,b` 和 [链接](https://example.com/a,b) 以及说明（note）哦！", out)
        self.assertIn("20:05 UTC 转出 18,270 枚 BTC，按 1:1 核验。", out)
        self.assertIn("x = [1, 2]", out)
        self.assertIn("![图](https://example.com/a.png)", out)
        self.assertEqual(out, normalize_chinese_punct.normalize(out))


if __name__ == "__main__":
    unittest.main()
