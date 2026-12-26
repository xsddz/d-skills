#!/usr/bin/env python3
"""Contract tests across SKILL.md, references, assets, and scripts."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "SKILL.md"
PROFILES = ROOT / "references" / "audience-profiles.md"


class SkillContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.skill = SKILL.read_text(encoding="utf-8")
        cls.profiles = PROFILES.read_text(encoding="utf-8")

    def test_core_workflow_and_guardrails_present(self) -> None:
        for phrase in (
            "版权先于采集",
            "逐篇精做",
            "翻译与改编分离",
            "忠实高于温柔",
            "失败保护数据",
            "scripts/fetch_source.py",
            "scripts/validate_library.py",
            "scripts/init_library.py",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.skill)

    def test_four_audience_profiles_documented(self) -> None:
        for profile in ("`prenatal`", "`toddler`", "`preschool`", "`early-reader`"):
            with self.subTest(profile=profile):
                self.assertIn(profile, self.profiles)

    def test_setup_memory_gotchas_and_assets_exist(self) -> None:
        for phrase in ("## 首次使用：初始化", "## 记忆与数据", "## 踩坑提醒（Gotchas）", "--remember"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.skill)
        self.assertTrue((ROOT / "assets" / "config.example.json").is_file())
        self.assertTrue((ROOT / "assets" / "sources.example.json").is_file())

    def test_no_private_host_publishing_or_obsolete_queue_coupling(self) -> None:
        files = [
            ROOT / "SKILL.md",
            *sorted((ROOT / "references").glob("*.md")),
            *sorted((ROOT / "assets").glob("*.json")),
            *sorted((ROOT / "scripts").glob("*.py")),
        ]
        for forbidden in (
            "/root/notes",
            "/root/.hermes",
            "dingzhihao",
            "notepub",
            "public_base_url",
            "prenatal-stories",
            "blocked_unsuitable_for_prenatal_adaptation",
            "not_applicable_source_zh",
            "config.toml",
            "XDG_CONFIG_HOME",
            "target_language",
            "<target-lang>",
            "queue.json",
            "manifest.json",
        ):
            for path in files:
                text = path.read_text(encoding="utf-8")
                with self.subTest(forbidden=forbidden, file=str(path.relative_to(ROOT))):
                    self.assertNotIn(forbidden, text)


if __name__ == "__main__":
    unittest.main()
