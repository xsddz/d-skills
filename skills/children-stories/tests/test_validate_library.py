#!/usr/bin/env python3
"""Regression tests for validate_library.py and init_library.py."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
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
                    "id": "source-one",
                    "title": "Story Collection",
                    "source_name": "Example Public Domain Library",
                    "catalog_url": "https://example.invalid/catalog",
                    "metadata_url": "https://example.invalid/metadata",
                    "text_url": "https://example.invalid/text",
                    "language": "en",
                    "license": "Public Domain",
                    "status": "verified_source",
                }
            ],
        }
        (self.base / "raw" / "finished-story.en.md").write_text("# Finished Story\n", encoding="utf-8")
        (self.base / "raw" / "finished-story.zh.md").write_text("# 完成的故事\n", encoding="utf-8")
        (self.base / "adapted" / "finished-story.zh.md").write_text("# 完成的故事（朗读版）\n", encoding="utf-8")
        self.manifest = {
            "finished-story": {
                "id": "finished-story",
                "story_key": "source-one::finished-story",
                "title": "Finished Story",
                "source_id": "source-one",
                "status": "adaptation_verified",
                "raw_path": "raw/finished-story.en.md",
                "translation_path": "raw/finished-story.zh.md",
                "adapted_path": "adapted/finished-story.zh.md",
            }
        }
        self.queue = {
            "updated_at": "2026-01-01T00:00:00Z",
            "summary": {"candidate": 999},
            "items": [
                {
                    "id": "new-story",
                    "story_key": "source-one::new-story",
                    "title": "New Story",
                    "source_id": "source-one",
                    "source_locator": "New Story",
                    "status": "candidate",
                    "priority": 10,
                    "reason": "Complete story",
                }
            ],
        }
        write_json(self.base / "library.json", self.library)
        write_json(self.base / "sources.json", self.sources)
        write_json(self.base / "manifest.json", self.manifest)
        write_json(self.base / "queue.json", self.queue)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def run_validate(self, *extra: str, env_override: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env.pop("CHILDREN_STORIES_CONFIG", None)
        env.pop("CHILDREN_STORIES_LIBRARY", None)
        if env_override:
            env.update(env_override)
        cmd = [sys.executable, str(VALIDATE)]
        if "--library-dir" not in extra and not (env_override and "CHILDREN_STORIES_LIBRARY" in env_override) and "--config" not in extra:
            cmd += ["--library-dir", str(self.base)]
        cmd += list(extra)
        return subprocess.run(cmd, check=False, capture_output=True, text=True, env=env)

    def test_valid_state_is_read_only_and_reports_next_work(self) -> None:
        protected = [self.base / f for f in ("library.json", "sources.json", "manifest.json", "queue.json")]
        before = {p: digest(p) for p in protected}

        result = self.run_validate("--check-files")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(before, {p: digest(p) for p in protected})
        report = json.loads(result.stdout)
        self.assertEqual(report["audience_profile"], "preschool")
        self.assertEqual(report["known_story_keys"], 2)
        self.assertEqual(report["summary"]["ledger_verified"], 1)
        self.assertEqual(report["next_candidate"]["id"], "new-story")
        self.assertEqual(report["next_source_to_inspect"]["source_id"], "source-one")
        self.assertTrue(report["warnings"])

    def test_missing_library_json_fails_closed(self) -> None:
        (self.base / "library.json").unlink()
        result = self.run_validate()
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing required file", result.stderr)

    def test_invalid_manifest_fails_closed_without_modifying_files(self) -> None:
        (self.base / "manifest.json").write_text("{ broken", encoding="utf-8")
        protected = [self.base / f for f in ("library.json", "sources.json", "manifest.json", "queue.json")]
        before = {p: digest(p) for p in protected}

        result = self.run_validate()

        self.assertEqual(result.returncode, 1)
        self.assertIn("invalid JSON", result.stderr)
        self.assertEqual(before, {p: digest(p) for p in protected})
        self.assertFalse((self.base / "manifest.json.invalid").exists())

    def test_unknown_source_id_fails(self) -> None:
        self.queue["items"][0]["source_id"] = "missing-source"
        self.queue["items"][0]["story_key"] = "missing-source::new-story"
        write_json(self.base / "queue.json", self.queue)

        result = self.run_validate()
        self.assertEqual(result.returncode, 1)
        self.assertIn("unknown source_id", result.stderr)

    def test_processed_story_cannot_remain_in_queue(self) -> None:
        self.queue["items"][0]["id"] = "finished-story-copy"
        self.queue["items"][0]["story_key"] = "source-one::finished-story"
        write_json(self.base / "queue.json", self.queue)
        before = digest(self.base / "queue.json")

        result = self.run_validate()
        self.assertEqual(result.returncode, 1)
        self.assertIn("already-processed story remains in queue", result.stderr)
        self.assertEqual(before, digest(self.base / "queue.json"))

    def test_check_files_reports_missing_adapted_file(self) -> None:
        (self.base / "adapted" / "finished-story.zh.md").unlink()
        result = self.run_validate("--check-files")
        self.assertEqual(result.returncode, 2)
        report = json.loads(result.stdout)
        self.assertTrue(any("adapted_path not found" in e for e in report["errors"]))

    def test_check_files_requires_paths_on_completed_story(self) -> None:
        del self.manifest["finished-story"]["adapted_path"]
        write_json(self.base / "manifest.json", self.manifest)
        result = self.run_validate("--check-files")
        self.assertEqual(result.returncode, 2)
        report = json.loads(result.stdout)
        self.assertTrue(any("missing required adapted_path" in e for e in report["errors"]))

    def test_queue_id_collision_with_manifest_fails_closed(self) -> None:
        self.queue["items"][0]["id"] = "finished-story"
        write_json(self.base / "queue.json", self.queue)
        result = self.run_validate()
        self.assertEqual(result.returncode, 1)
        self.assertIn("collides with existing manifest story id", result.stderr)

    def test_in_progress_stories_are_surfaced(self) -> None:
        self.manifest["half-done"] = {
            "id": "half-done",
            "story_key": "source-one::half-done",
            "title": "Half Done",
            "source_id": "source-one",
            "status": "translated_draft",
        }
        write_json(self.base / "manifest.json", self.manifest)
        result = self.run_validate()
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["summary"]["ledger_in_progress"], 1)
        self.assertEqual([s["id"] for s in report["in_progress_stories"]], ["half-done"])

    def test_malformed_config_fails_closed_as_json(self) -> None:
        cfg = Path(self.temporary.name) / "broken.json"
        cfg.write_text('{"library_dir": "unterminated', encoding="utf-8")
        result = self.run_validate("--config", str(cfg))
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("Traceback", result.stderr)
        err = json.loads(result.stderr)
        self.assertIn("error", err)

    def test_config_json_resolves_library_dir(self) -> None:
        zh_base = Path(self.temporary.name) / "睡前故事库"
        self.base.rename(zh_base)
        cfg = Path(self.temporary.name) / "config.json"
        cfg.write_text(json.dumps({"library_dir": str(zh_base)}, ensure_ascii=False), encoding="utf-8")
        result = self.run_validate("--config", str(cfg))
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(Path(report["library_dir"]), zh_base.resolve())

    def test_missing_library_dir_explains_setup(self) -> None:
        cfg = Path(self.temporary.name) / "empty.json"
        cfg.write_text("{}", encoding="utf-8")
        result = self.run_validate("--config", str(cfg))
        self.assertEqual(result.returncode, 1)
        self.assertIn("first-use setup", result.stderr)

    def test_init_library_bootstraps_and_refuses_overwrite(self) -> None:
        fresh = Path(self.temporary.name) / "fresh-lib"
        r1 = subprocess.run(
            [sys.executable, str(INIT), "--library-dir", str(fresh), "--profile", "toddler"],
            check=False, capture_output=True, text=True,
        )
        self.assertEqual(r1.returncode, 0, r1.stderr)
        meta = json.loads((fresh / "library.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["audience_profile"], "toddler")
        self.assertTrue((fresh / "raw").is_dir())
        self.assertTrue((fresh / "adapted").is_dir())

        r2 = subprocess.run(
            [sys.executable, str(INIT), "--library-dir", str(fresh), "--profile", "prenatal"],
            check=False, capture_output=True, text=True,
        )
        self.assertEqual(r2.returncode, 1)
        self.assertIn("refusing to overwrite", r2.stderr)
        meta_after = json.loads((fresh / "library.json").read_text(encoding="utf-8"))
        self.assertEqual(meta_after["audience_profile"], "toddler")

    def test_init_library_custom_profile(self) -> None:
        custom = Path(self.temporary.name) / "custom-lib"
        r = subprocess.run(
            [sys.executable, str(INIT), "--library-dir", str(custom), "--profile", "custom"],
            check=False, capture_output=True, text=True,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        meta = json.loads((custom / "library.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["audience_profile"], "custom")
        self.assertTrue(meta.get("audience_notes"))


if __name__ == "__main__":
    unittest.main()
