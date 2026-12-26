#!/usr/bin/env python3
"""Regression tests for ordinary X post media inspection."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from inspect_x_post_media import (
    audit,
    canonical_text,
    check_media,
    media_items,
    mp4_candidates,
    original_media_pages,
)


class CanonicalTextTests(unittest.TestCase):
    def test_expanded_tweet_text_wins_over_raw_text_object(self):
        tweet = {
            "text": "watch https://x.com/original/status/100/video/1",
            "raw_text": {"text": "watch https://t.co/short"},
        }
        self.assertEqual(
            canonical_text(tweet),
            "watch https://x.com/original/status/100/video/1",
        )

    def test_raw_text_object_is_fallback_when_text_is_missing(self):
        self.assertEqual(
            canonical_text({"raw_text": {"text": "fallback body"}}),
            "fallback body",
        )

    def test_legacy_string_raw_text_is_still_supported(self):
        self.assertEqual(canonical_text({"raw_text": "legacy body"}), "legacy body")


class CandidateSelectionTests(unittest.TestCase):
    def test_mp4_candidates_are_sorted_by_resolution_then_bitrate(self):
        video = {
            "type": "video",
            "variants": [
                {
                    "url": "https://video.twimg.com/x/640x360/low.mp4",
                    "bitrate": 832000,
                    "content_type": "video/mp4",
                },
                {
                    "url": "https://video.twimg.com/x/1924x1080/high.mp4",
                    "bitrate": 10368000,
                    "content_type": "video/mp4",
                },
                {
                    "url": "https://video.twimg.com/x/pl/master.m3u8",
                    "content_type": "application/x-mpegURL",
                },
                {
                    "url": "https://video.twimg.com/x/1282x720/mid.mp4",
                    "bitrate": 2176000,
                    "content_type": "video/mp4",
                },
            ],
        }
        candidates = mp4_candidates(video)
        self.assertEqual(
            [(item["width"], item["height"]) for item in candidates],
            [(1924, 1080), (1282, 720), (640, 360)],
        )

    def test_duplicate_formats_are_removed(self):
        url = "https://video.twimg.com/x/1280x720/video.mp4"
        video = {
            "variants": [{"url": url, "content_type": "video/mp4"}],
            "formats": [{"url": url, "container": "mp4"}],
        }
        self.assertEqual(len(mp4_candidates(video)), 1)


class MediaOrderAndPageTests(unittest.TestCase):
    def test_media_all_preserves_image_gif_video_order(self):
        tweet = {
            "media": {
                "all": [
                    {"type": "photo", "id": "1", "url": "https://img/1.jpg"},
                    {"type": "gif", "id": "2", "url": "https://video/2.mp4"},
                    {"type": "video", "id": "3", "url": "https://video/3.mp4"},
                ],
                "photos": [{"type": "photo", "id": "1"}],
                "videos": [{"type": "video", "id": "3"}],
            }
        }
        items, warnings = media_items(tweet)
        self.assertEqual([item["id"] for item in items], ["1", "2", "3"])
        self.assertEqual(warnings, [])

    def test_preserves_media_pages_that_appear_in_expanded_text(self):
        items = [{"type": "photo"}, {"type": "video"}]
        tweet = {
            "url": "https://x.com/reposter/status/200",
            "text": (
                "see https://x.com/original/status/100/photo/1 "
                "and https://x.com/original/status/100/video/1"
            ),
            "raw_text": {"text": "see https://t.co/a https://t.co/b"},
        }
        self.assertEqual(
            original_media_pages(tweet, items),
            [
                "https://x.com/original/status/100/photo/1",
                "https://x.com/original/status/100/video/1",
            ],
        )

    def test_does_not_synthesize_missing_media_pages(self):
        items = [{"type": "photo"}, {"type": "gif"}, {"type": "video"}]
        tweet = {"url": "https://x.com/author/status/200", "text": "media"}
        self.assertEqual(original_media_pages(tweet, items), ["", "", ""])

    def test_publisher_does_not_authorize_guessing_a_media_page(self):
        items = [
            {
                "type": "video",
                "publisher": {"screen_name": "original"},
            }
        ]
        tweet = {"url": "https://x.com/reposter/status/200", "text": "media"}
        self.assertEqual(original_media_pages(tweet, items), [""])


class AuditAndCheckTests(unittest.TestCase):
    def mixed_fixture(self):
        return {
            "tweet": {
                "id": "200",
                "url": "https://x.com/reposter/status/200",
                "text": (
                    "media https://x.com/original/status/100/photo/1 "
                    "https://x.com/original/status/100/video/1 "
                    "https://x.com/original/status/100/video/2"
                ),
                "raw_text": {"text": "media https://t.co/short"},
                "author": {"name": "A", "screen_name": "a", "id": "1"},
                "media": {
                    "all": [
                        {
                            "type": "photo",
                            "id": "photo-1",
                            "url": "https://pbs.twimg.com/media/photo.jpg?name=orig",
                            "width": 1600,
                            "height": 1200,
                            "altText": "Source alt text",
                        },
                        {
                            "type": "gif",
                            "id": "gif-1",
                            "url": "https://pbs.twimg.com/gif-thumb.jpg",
                            "thumbnail_url": "https://pbs.twimg.com/gif-thumb.jpg",
                            "transcode_url": "https://video.twimg.com/x/800x450/animation.mp4",
                            "width": 800,
                            "height": 450,
                        },
                        {
                            "type": "video",
                            "id": "video-1",
                            "thumbnail_url": "https://pbs.twimg.com/video-thumb.jpg",
                            "publisher": {
                                "name": "Original",
                                "screen_name": "original",
                                "id": "2",
                                "url": "https://x.com/original",
                            },
                            "variants": [
                                {
                                    "url": "https://video.twimg.com/x/1920x1080/high.mp4",
                                    "bitrate": 8000000,
                                    "content_type": "video/mp4",
                                },
                                {
                                    "url": "https://video.twimg.com/x/1280x720/mid.mp4",
                                    "bitrate": 2000000,
                                    "content_type": "video/mp4",
                                },
                            ],
                        },
                    ],
                    "photos": [{"type": "photo", "id": "photo-1"}],
                    "videos": [{"type": "video", "id": "video-1"}],
                },
            }
        }

    def test_audit_reports_images_gifs_and_videos_in_source_order(self):
        result = audit(self.mixed_fixture())
        self.assertEqual(result["media_count"], 3)
        self.assertEqual(result["image_count"], 1)
        self.assertEqual(result["gif_count"], 1)
        self.assertEqual(result["video_count"], 1)
        self.assertEqual([item["type"] for item in result["media"]], ["image", "gif", "video"])
        self.assertEqual(result["images"][0]["alt_text"], "Source alt text")
        self.assertEqual(
            result["videos"][0]["publisher"]["screen_name"], "original"
        )
        self.assertEqual(result["warnings"], [])

    def test_article_payload_warns_to_use_article_parser(self):
        payload = self.mixed_fixture()
        payload["tweet"]["article"] = {"content": {}}
        self.assertIn(
            "tweet.article exists; use the X Article parser instead",
            audit(payload)["warnings"],
        )

    @patch("inspect_x_post_media.ffprobe_video")
    @patch("inspect_x_post_media.curl_content_type")
    def test_check_media_verifies_image_gif_and_video(self, mock_http, mock_probe):
        mock_http.side_effect = [
            (True, "image/jpeg", ""),
            (True, "video/mp4", ""),
            (True, "video/mp4", ""),
        ]
        mock_probe.side_effect = [
            (
                True,
                {"codec_name": "h264", "width": 800, "height": 450, "duration": 5.0, "format_name": "mp4"},
                "",
            ),
            (
                True,
                {"codec_name": "h264", "width": 1920, "height": 1080, "duration": 60.0, "format_name": "mp4"},
                "",
            ),
        ]
        result = check_media(self.mixed_fixture(), timeout=1)
        self.assertTrue(result["ok"])
        self.assertEqual(result["images"][0]["selected"]["content_type"], "image/jpeg")
        self.assertEqual(result["gifs"][0]["selected"]["probe"]["width"], 800)
        self.assertEqual(result["videos"][0]["selected"]["probe"]["width"], 1920)

    @patch("inspect_x_post_media.ffprobe_video")
    @patch("inspect_x_post_media.curl_content_type")
    def test_video_falls_back_when_highest_quality_is_unreachable(
        self, mock_http, mock_probe
    ):
        payload = self.mixed_fixture()
        payload["tweet"]["media"]["all"] = [payload["tweet"]["media"]["all"][2]]
        payload["tweet"]["text"] = "video"
        mock_http.side_effect = [
            (False, "", "HTTP failure"),
            (True, "video/mp4", ""),
        ]
        mock_probe.return_value = (
            True,
            {"codec_name": "h264", "width": 1280, "height": 720, "duration": 60.0, "format_name": "mp4"},
            "",
        )
        result = check_media(payload, timeout=1)
        self.assertTrue(result["ok"])
        selected = result["videos"][0]["selected"]
        self.assertEqual((selected["width"], selected["height"]), (1280, 720))
        self.assertEqual(len(result["videos"][0]["attempts"]), 2)

    @patch("inspect_x_post_media.curl_content_type")
    def test_all_media_failures_return_not_ok(self, mock_http):
        payload = self.mixed_fixture()
        payload["tweet"]["media"]["all"] = [payload["tweet"]["media"]["all"][0]]
        mock_http.return_value = (False, "", "HTTP failure")
        self.assertFalse(check_media(payload, timeout=1)["ok"])

    @patch("inspect_x_post_media.curl_content_type")
    def test_all_mp4_candidates_failing_returns_not_ok(self, mock_http):
        payload = self.mixed_fixture()
        payload["tweet"]["media"]["all"] = [payload["tweet"]["media"]["all"][2]]
        payload["tweet"]["text"] = "video"
        mock_http.return_value = (False, "", "HTTP failure")
        result = check_media(payload, timeout=1)
        self.assertFalse(result["ok"])
        self.assertIsNone(result["videos"][0]["selected"])
        self.assertEqual(len(result["videos"][0]["attempts"]), 2)

    def test_missing_media_all_with_mixed_groups_warns_about_order(self):
        payload = self.mixed_fixture()
        del payload["tweet"]["media"]["all"]
        result = audit(payload)
        self.assertIn(
            "tweet.media.all is missing; cross-type source order cannot be verified",
            result["warnings"],
        )

    def test_empty_media_all_does_not_silently_drop_grouped_media(self):
        payload = self.mixed_fixture()
        payload["tweet"]["media"]["all"] = []
        payload["tweet"]["media"]["videos"] = []
        result = audit(payload)
        self.assertEqual(result["media_count"], 1)
        self.assertEqual(result["image_count"], 1)
        self.assertIn(
            "tweet.media.all is empty while grouped media exists",
            result["warnings"],
        )

    @patch("inspect_x_post_media.ffprobe_video")
    @patch("inspect_x_post_media.curl_content_type")
    def test_audit_warning_blocks_check_media_success(self, mock_http, mock_probe):
        payload = self.mixed_fixture()
        payload["tweet"]["article"] = {"content": {}}
        mock_http.return_value = (True, "video/mp4", "")
        mock_probe.return_value = (
            True,
            {"codec_name": "h264", "width": 1920, "height": 1080, "duration": 60.0, "format_name": "mp4"},
            "",
        )
        self.assertFalse(check_media(payload, timeout=1)["ok"])

    def test_text_only_post_is_valid_audit_but_not_media_check(self):
        payload = {
            "tweet": {
                "id": "300",
                "url": "https://x.com/a/status/300",
                "text": "text only",
                "media": {},
            }
        }
        self.assertEqual(audit(payload)["warnings"], [])
        self.assertFalse(check_media(payload, timeout=1)["ok"])


if __name__ == "__main__":
    unittest.main()
