#!/usr/bin/env python3
"""Focused regressions for X Article plaintext-to-Markdown rendering."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from parse_x_article import (
    BLOCK_PREFIX,
    escape_plain_paragraph_marker,
    parse,
    render_inline,
    render_tweet_embed,
)


class LiteralAngleBracketTests(unittest.TestCase):
    def test_plain_placeholder_is_escaped(self):
        block = {"text": "<service>-debugging"}
        self.assertEqual(render_inline(block, {}), r"\<service\>-debugging")

    def test_placeholder_keeps_draftjs_link_and_style_offsets(self):
        block = {
            "text": "See <service> docs",
            "entityRanges": [{"offset": 4, "length": 9, "key": 0}],
            "inlineStyleRanges": [{"offset": 4, "length": 9, "style": "Bold"}],
        }
        ent = {"0": ("LINK", "https://example.com/docs")}
        self.assertEqual(
            render_inline(block, ent),
            r"See [**\<service\>**](https://example.com/docs) docs",
        )

    def test_parser_generated_inline_media_html_stays_raw(self):
        block = {
            "text": "media",
            "entityRanges": [{"offset": 0, "length": 5, "key": 0}],
        }
        ent = {
            "0": (
                "MEDIA",
                [{"kind": "video", "url": "https://example.com/video.mp4"}],
            )
        }
        self.assertEqual(
            render_inline(block, ent),
            '<video controls src="https://example.com/video.mp4"></video>',
        )

    def test_unbound_object_replacement_before_link_is_removed_after_offsets(self):
        block = {
            "text": "a \uFFFC30 day sprint",
            "entityRanges": [{"offset": 3, "length": 13, "key": 0}],
        }
        ent = {"0": ("LINK", "https://example.com/sprint")}
        self.assertEqual(
            render_inline(block, ent),
            "a [30 day sprint](https://example.com/sprint)",
        )


class TweetEmbedProtocolTests(unittest.TestCase):
    def _parse_tweet_entity(self, tweet_id):
        payload = {
            "tweet": {
                "url": "https://x.com/example/status/1",
                "author": {"name": "Example", "screen_name": "example"},
                "article": {
                    "title": "Embed fixture",
                    "created_at": "2026-01-01T00:00:00.000Z",
                    "media_entities": [],
                    "content": {
                        "entityMap": [
                            {
                                "key": "0",
                                "value": {
                                    "type": "TWEET",
                                    "data": {"tweetId": tweet_id},
                                },
                            }
                        ],
                        "blocks": [
                            {
                                "type": "atomic",
                                "text": " ",
                                "entityRanges": [{"offset": 0, "length": 1, "key": 0}],
                            }
                        ],
                    },
                },
            }
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "article.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            return parse(path)

    def test_valid_tweet_uses_declarative_embed_with_fallback_link(self):
        tweet_id = "2090546476464451907"
        url = f"https://x.com/i/status/{tweet_id}"
        expected = (
            '<figure class="external-embed" data-embed-provider="x" '
            f'data-embed-id="{tweet_id}">\n'
            f'  <a href="{url}">{url}</a>\n'
            "</figure>"
        )
        self.assertEqual(render_tweet_embed(tweet_id), expected)
        result = self._parse_tweet_entity(tweet_id)
        self.assertIn(expected, result["body"])
        self.assertEqual(result["audit"]["atomic"]["TWEET"], 1)
        self.assertEqual(result["audit"]["warnings"], [])

    def test_missing_or_non_numeric_tweet_id_fails_closed(self):
        for tweet_id in (None, "", "abc", '123\"><script>alert(1)</script>'):
            with self.subTest(tweet_id=tweet_id):
                self.assertIsNone(render_tweet_embed(tweet_id))
                result = self._parse_tweet_entity(tweet_id)
                self.assertNotIn("external-embed", result["body"])
                self.assertEqual(result["audit"]["atomic"]["TWEET"], 1)
                self.assertEqual(len(result["audit"]["warnings"]), 1)


class MarkdownFidelityTests(unittest.TestCase):
    def test_unstyled_numbered_subsection_stays_literal_paragraph_text(self):
        self.assertEqual(
            escape_plain_paragraph_marker("1. Machine configuration"),
            r"1\. Machine configuration",
        )
        self.assertEqual(
            escape_plain_paragraph_marker("2) Network settings"),
            r"2\) Network settings",
        )
        self.assertEqual(escape_plain_paragraph_marker("Version 3.14"), "Version 3.14")

    def test_empty_atomic_spacer_is_accounted_without_warning(self):
        payload = {
            "tweet": {
                "url": "https://x.com/example/status/1",
                "author": {"name": "Example", "screen_name": "example"},
                "article": {
                    "title": "Empty atomic fixture",
                    "created_at": "2026-01-01T00:00:00.000Z",
                    "media_entities": [],
                    "content": {
                        "entityMap": [],
                        "blocks": [{
                            "type": "atomic", "text": "", "data": {},
                            "entityRanges": [], "inlineStyleRanges": [],
                        }],
                    },
                },
            }
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "article.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            result = parse(path)
        self.assertEqual(result["audit"]["atomic"]["EMPTY"], 1)
        self.assertEqual(result["audit"]["warnings"], [])

    def test_unstyled_url_underscores_are_not_escaped(self):
        url = "https://laojin.blog/blog/20261125_gflow_cli_google_flow"
        self.assertEqual(render_inline({"text": url}, {}), url)

    def test_literal_backticks_are_not_reinterpreted_as_inline_code(self):
        self.assertEqual(
            render_inline({"text": "Run `claude doctor` now"}, {}),
            r"Run \`claude doctor\` now",
        )

    def test_bold_range_crossing_newlines_wraps_each_visible_line(self):
        text = "\nThen: Give rules\nNow: Use judgement\nBody"
        block = {
            "text": text,
            "inlineStyleRanges": [
                {
                    "offset": 0,
                    "length": len("\nThen: Give rules\nNow: Use judgement"),
                    "style": "Bold",
                }
            ],
        }
        self.assertEqual(
            render_inline(block, {}),
            "\n**Then: Give rules**\n**Now: Use judgement**\nBody",
        )

    def test_bold_range_ending_on_newline_keeps_delimiter_valid(self):
        block = {
            "text": "System Prompt\nBody",
            "inlineStyleRanges": [
                {"offset": 0, "length": len("System Prompt\n"), "style": "Bold"}
            ],
        }
        self.assertEqual(render_inline(block, {}), "**System Prompt**\nBody")

    def test_emphasis_trailing_separator_before_word_moves_outside_wrapper(self):
        text = "Different model, fresh context -checks paths"
        block = {
            "text": text,
            "inlineStyleRanges": [
                {"offset": 0, "length": len("Different model, fresh context -"), "style": "Bold"}
            ],
        }
        self.assertEqual(
            render_inline(block, {}),
            "**Different model, fresh context** -checks paths",
        )

    def test_emphasis_punctuation_before_whitespace_stays_in_wrapper(self):
        text = "Important: next"
        block = {
            "text": text,
            "inlineStyleRanges": [
                {"offset": 0, "length": len("Important:"), "style": "Bold"}
            ],
        }
        self.assertEqual(render_inline(block, {}), "**Important:** next")

    def test_nested_italic_and_bold_ranges_restore_all_placeholders(self):
        text = "They assume learning is an input process."
        block = {
            "text": text,
            "inlineStyleRanges": [
                {"offset": 0, "length": len(text), "style": "Italic"},
                {"offset": text.index("input"), "length": len("input"), "style": "Bold"},
            ],
        }
        self.assertEqual(
            render_inline(block, {}),
            "*They assume learning is an **input** process.*",
        )
        self.assertNotIn("XARTICLERAW", render_inline(block, {}))

    def test_draft_heading_levels_are_preserved(self):
        self.assertEqual(BLOCK_PREFIX["header-one"], "# ")
        self.assertEqual(BLOCK_PREFIX["header-two"], "## ")
        self.assertEqual(BLOCK_PREFIX["header-three"], "### ")


if __name__ == "__main__":
    unittest.main()
