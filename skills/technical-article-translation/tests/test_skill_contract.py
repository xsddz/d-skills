#!/usr/bin/env python3
"""Contract tests for technical-article-translation."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class SkillContractTests(unittest.TestCase):
    def test_expected_files_exist(self) -> None:
        for rel in (
            "SKILL.md",
            "assets/config.example.json",
            "references/translation-rules.md",
            "references/source-fetching.md",
            "references/academic-paper.md",
            "scripts/parse_x_article.py",
            "scripts/inspect_x_post_media.py",
            "scripts/normalize_chinese_punct.py",
            "scripts/verify_translation.py",
            "scripts/verify_source_code_blocks.py",
        ):
            with self.subTest(path=rel):
                self.assertTrue((ROOT / rel).is_file())

    def test_core_sections_present_in_skill_md(self) -> None:
        skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        for phrase in (
            "## 核心原则：先确立英文基准，再严格译自英文",
            "## 交付形态",
            "## 首次使用：初始化",
            "## 核心工作流",
            "## 踩坑提醒（Gotchas）",
            "references/translation-rules.md",
            "references/source-fetching.md",
            "references/academic-paper.md",
            "scripts/verify_translation.py",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, skill)

    def test_no_private_paths_or_publishing_coupling(self) -> None:
        files = [
            ROOT / "SKILL.md",
            *sorted((ROOT / "assets").glob("*.json")),
            *sorted((ROOT / "references").glob("*.md")),
            *sorted((ROOT / "scripts").glob("*.py")),
        ]
        for forbidden in (
            "notepub",
            "dingzhihao",
            "/root/notes",
            "/root/.hermes",
            "~/.hermes",
            "Hermes",
            "raw/llm-series",
            "raw/agents-series",
            "verify_translation_publish",
            "verify_bilingual_structure",
        ):
            for path in files:
                text = path.read_text(encoding="utf-8")
                with self.subTest(forbidden=forbidden, file=str(path.relative_to(ROOT))):
                    self.assertNotIn(forbidden, text)


if __name__ == "__main__":
    unittest.main()
