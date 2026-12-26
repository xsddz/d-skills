#!/usr/bin/env python3
"""Regression tests for validate_library.py and init_library.py."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
VALIDATE = SCRIPTS / "validate_library.py"
INIT = SCRIPTS / "init_library.py"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class LibraryValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name) / "stories"
        (self.base / "raw").mkdir(parents=True)
        (self.base / "adapted").mkdir(parents=True)

        self.library = {
            "version": 1,
            "name": "Test Preschool Stories",
            "audience_profile": "preschool",
        }
        self.sources = {
            "version": 1,
            "sources": [
                {
                    "id": "source-en",
                    "title": "English Fables",
                    "source_name": "Example Public Domain Library",
                    "catalog_url": "https://example.invalid/en-catalog",
                    "text_url": "https://example.invalid/en-text",
                    "language": "en",
                    "license": "Public Domain",
                    "status": "verified_source",
                },
                {
                    "id": "source-zh",
                    "title": "中文古籍寓言",
                    "source_name": "Wikisource",
                    "catalog_url": "https://example.invalid/zh-catalog",
                    "text_url": "https://example.invalid/zh-text",
                    "language": "zh",
                    "license": "Public Domain",
                    "status": "verified_source",
                },
            ],
        }
        (self.base / "raw" / "finished-story.en.md").write_text("# Finished Story\n", encoding="utf-8")
        (self.base / "raw" / "finished-story.zh.md").write_text("# 完成的故事\n", encoding="utf-8")
        (self.base / "adapted" / "finished-story.zh.md").write_text("# 完成的故事（朗读版）\n", encoding="utf-8")
        self.stories = {
            "finished-story": {
                "id": "finished-story",
                "story_key": "source-en::finished-story",
                "title": "Finished Story",
                "title_zh": "完成的故事",
                "source_id": "source-en",
                "source_language": "en",
                "audience_profile": "preschool",
                "status": "done",
                "raw_path": "raw/finished-story.en.md",
                "translation_path": "raw/finished-story.zh.md",
                "adapted_path": "adapted/finished-story.zh.md",
            }
        }
        write_json(self.base / "library.json", self.library)
        write_json(self.base / "sources.json", self.sources)
        write_json(self.base / "stories.json", self.stories)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def run_validate(self, *extra: str) -> subprocess.CompletedProcess[str]:
        cmd = [sys.executable, "-B", str(VALIDATE)]
        if "--library-dir" not in extra and "--config" not in extra:
            cmd += ["--library-dir", str(self.base)]
        cmd += list(extra)
        return subprocess.run(cmd, check=False, capture_output=True, text=True)

    def test_valid_state_is_read_only_and_reports_summary(self) -> None:
        protected = [self.base / f for f in ("library.json", "sources.json", "stories.json")]
        before = {p: digest(p) for p in protected}

        result = self.run_validate("--check-files")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(before, {p: digest(p) for p in protected})
        report = json.loads(result.stdout)
        self.assertEqual(report["audience_profile"], "preschool")
        self.assertEqual(report["known_story_keys"], 1)
        self.assertEqual(report["summary"]["done"], 1)
        self.assertEqual(report["next_source_to_inspect"]["source_id"], "source-zh")

    def test_missing_library_json_fails_closed(self) -> None:
        (self.base / "library.json").unlink()
        result = self.run_validate()
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing required file", result.stderr)

    def test_invalid_stories_json_fails_closed_without_modifying_files(self) -> None:
        (self.base / "stories.json").write_text("{ broken", encoding="utf-8")
        protected = [self.base / f for f in ("library.json", "sources.json", "stories.json")]
        before = {p: digest(p) for p in protected}

        result = self.run_validate()

        self.assertEqual(result.returncode, 1)
        self.assertIn("invalid JSON", result.stderr)
        self.assertEqual(before, {p: digest(p) for p in protected})
        self.assertFalse((self.base / "stories.json.invalid").exists())

    def test_invalid_status_fails_closed(self) -> None:
        self.stories["finished-story"]["status"] = "adaptation_verifed"
        write_json(self.base / "stories.json", self.stories)
        result = self.run_validate()
        self.assertEqual(result.returncode, 1)
        self.assertIn("status must be one of", result.stderr)

    def test_unknown_source_id_fails(self) -> None:
        self.stories["finished-story"]["source_id"] = "missing-source"
        self.stories["finished-story"]["story_key"] = "missing-source::finished-story"
        write_json(self.base / "stories.json", self.stories)
        result = self.run_validate()
        self.assertEqual(result.returncode, 1)
        self.assertIn("unknown source_id", result.stderr)

    def test_duplicate_story_key_fails(self) -> None:
        self.stories["copy"] = dict(self.stories["finished-story"], id="copy")
        write_json(self.base / "stories.json", self.stories)
        result = self.run_validate()
        self.assertEqual(result.returncode, 1)
        self.assertIn("duplicate story_key", result.stderr)

    def test_check_files_requires_translation_for_non_chinese_done_story(self) -> None:
        del self.stories["finished-story"]["translation_path"]
        write_json(self.base / "stories.json", self.stories)
        result = self.run_validate("--check-files")
        self.assertEqual(result.returncode, 2)
        report = json.loads(result.stdout)
        self.assertTrue(any("missing required translation_path" in e for e in report["errors"]))

    def test_chinese_original_does_not_require_translation_path(self) -> None:
        (self.base / "raw" / "zh-fable.zh.md").write_text("# 守株待兔\n", encoding="utf-8")
        (self.base / "adapted" / "zh-fable.zh.md").write_text("# 守株待兔（朗读版）\n", encoding="utf-8")
        self.stories["zh-fable"] = {
            "id": "zh-fable",
            "story_key": "source-zh::shou-zhu-dai-tu",
            "title": "守株待兔",
            "source_id": "source-zh",
            "source_language": "zh",
            "status": "done",
            "raw_path": "raw/zh-fable.zh.md",
            "adapted_path": "adapted/zh-fable.zh.md",
        }
        write_json(self.base / "stories.json", self.stories)
        result = self.run_validate("--check-files")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_skipped_story_rejects_paths_and_leftover_files(self) -> None:
        (self.base / "raw" / "bad-story.en.md").write_text("leftover", encoding="utf-8")
        self.stories["bad-story"] = {
            "id": "bad-story",
            "story_key": "source-en::bad-story",
            "title": "Bad Story",
            "source_id": "source-en",
            "status": "skipped",
            "skip_reason": "unsuitable_for_audience",
            "reason": "Too frightening without altering the ending",
            "raw_path": "raw/bad-story.en.md",
        }
        write_json(self.base / "stories.json", self.stories)
        result = self.run_validate("--check-files")
        self.assertEqual(result.returncode, 2)
        report = json.loads(result.stdout)
        self.assertTrue(any("must not retain raw_path" in e for e in report["errors"]))
        self.assertTrue(any("leftover file on disk" in e for e in report["errors"]))

    def test_skipped_story_requires_valid_skip_reason(self) -> None:
        self.stories["bad-story"] = {
            "id": "bad-story",
            "story_key": "source-en::bad-story",
            "title": "Bad Story",
            "source_id": "source-en",
            "status": "skipped",
            "skip_reason": "other",
            "reason": "no reason",
        }
        write_json(self.base / "stories.json", self.stories)
        result = self.run_validate()
        self.assertEqual(result.returncode, 1)
        self.assertIn("skip_reason must be one of", result.stderr)

    def test_in_progress_stories_are_surfaced(self) -> None:
        self.stories["half-done"] = {
            "id": "half-done",
            "story_key": "source-en::half-done",
            "title": "Half Done",
            "source_id": "source-en",
            "status": "in_progress",
        }
        write_json(self.base / "stories.json", self.stories)
        result = self.run_validate()
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["summary"]["in_progress"], 1)
        self.assertEqual([s["id"] for s in report["in_progress_stories"]], ["half-done"])

    def test_config_json_resolves_library_dir_and_rejects_unknown_keys(self) -> None:
        zh_base = Path(self.temporary.name) / "睡前故事库"
        self.base.rename(zh_base)
        cfg = Path(self.temporary.name) / "config.json"
        cfg.write_text(json.dumps({"library_dir": str(zh_base)}, ensure_ascii=False), encoding="utf-8")
        result = self.run_validate("--config", str(cfg))
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(Path(report["library_dir"]), zh_base.resolve())

        bad_cfg = Path(self.temporary.name) / "typo.json"
        bad_cfg.write_text(json.dumps({"dir": str(zh_base)}), encoding="utf-8")
        bad_res = self.run_validate("--config", str(bad_cfg))
        self.assertEqual(bad_res.returncode, 1)
        self.assertIn("unknown key", bad_res.stderr)

    def test_check_remote_deduplicates_identical_urls(self) -> None:
        hits: list[str] = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def do_GET(self):
                hits.append(self.path)
                body = b"Public domain text"
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            self.sources["sources"] = [{
                "id": "source-en",
                "title": "English Fables",
                "source_name": "Local Mock",
                "catalog_url": f"http://127.0.0.1:{port}/book",
                "metadata_url": f"http://127.0.0.1:{port}/book",
                "text_url": f"http://127.0.0.1:{port}/book.txt",
                "language": "en",
                "license": "Public Domain",
                "status": "verified_source",
            }]
            write_json(self.base / "sources.json", self.sources)
            result = self.run_validate("--check-remote")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(len(report["remote_checks"]), 2)
            self.assertEqual(hits, ["/book", "/book.txt"])
        finally:
            server.shutdown()
            server.server_close()

    def test_init_library_bootstraps_and_refuses_overwrite(self) -> None:
        fresh = Path(self.temporary.name) / "fresh-lib"
        r1 = subprocess.run(
            [sys.executable, "-B", str(INIT), "--library-dir", str(fresh), "--profile", "toddler"],
            check=False, capture_output=True, text=True,
        )
        self.assertEqual(r1.returncode, 0, r1.stderr)
        meta = json.loads((fresh / "library.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["audience_profile"], "toddler")
        self.assertTrue((fresh / "stories.json").is_file())
        self.assertFalse((fresh / "queue.json").exists())
        self.assertFalse((fresh / "manifest.json").exists())

        r2 = subprocess.run(
            [sys.executable, "-B", str(INIT), "--library-dir", str(fresh), "--profile", "prenatal"],
            check=False, capture_output=True, text=True,
        )
        self.assertEqual(r2.returncode, 1)
        self.assertIn("refusing to overwrite", r2.stderr)
        meta_after = json.loads((fresh / "library.json").read_text(encoding="utf-8"))
        self.assertEqual(meta_after["audience_profile"], "toddler")

    def test_init_library_custom_profile(self) -> None:
        custom = Path(self.temporary.name) / "custom-lib"
        r = subprocess.run(
            [sys.executable, "-B", str(INIT), "--library-dir", str(custom), "--profile", "custom"],
            check=False, capture_output=True, text=True,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        meta = json.loads((custom / "library.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["audience_profile"], "custom")
        self.assertTrue(meta.get("audience_notes"))


if __name__ == "__main__":
    unittest.main()
