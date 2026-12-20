#!/usr/bin/env python3
"""Contract tests for workflow rules documented in SKILL.md and references."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "SKILL.md"
PROFILES = ROOT / "references" / "audience-profiles.md"
CONFIG_DOC = ROOT / "references" / "configuration.md"


class SkillContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.skill = SKILL.read_text(encoding="utf-8")
        cls.profiles = PROFILES.read_text(encoding="utf-8")
        cls.config_example = CONFIG_DOC.read_text(encoding="utf-8")

    def test_explicit_count_is_a_total_processing_quota(self) -> None:
        for phrase in (
            "处理总配额",
            "断点续跑优先",
            "共同占用本次处理配额",
            "这是来源维护动作，不自动增加处理配额",
            "只加入 `queue.json`，留待下次处理",
            "不得为了自动检查把 N 篇变成 N+1 篇",
            "不计入成功处理配额",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.skill)

    def test_state_check_is_read_only_and_has_no_derived_artifact(self) -> None:
        for phrase in (
            "仅在标准输出返回摘要",
            "不写入任何项目文件",
            "不另存派生预览",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.skill)

    def test_faithful_translation_and_invariants_guardrails(self) -> None:
        for phrase in (
            "翻译与适配分离",
            "忠实高于温柔",
            "7 项故事不变量",
            "四方复核",
            "blocked_unsuitable_for_audience",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.skill)

    def test_four_audience_profiles_documented(self) -> None:
        for profile in ("`prenatal`", "`toddler`", "`preschool`", "`early-reader`"):
            with self.subTest(profile=profile):
                self.assertIn(profile, self.profiles)

    def test_story_replacement_is_a_pure_content_closed_loop(self) -> None:
        for phrase in (
            "不得删除该台账记录",
            "删除旧故事在 `raw/`、`adapted/` 下的正文文件",
            "只补足撤下数量，不借机扩大配额",
            "有效故事总数与替换前一致",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.skill)

    def test_no_private_host_or_publishing_coupling(self) -> None:
        docs = [
            self.skill,
            self.config_example,
            (ROOT / "references" / "data-contract.md").read_text(encoding="utf-8"),
            (ROOT / "references" / "configuration.md").read_text(encoding="utf-8"),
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
        ):
            for idx, doc in enumerate(docs):
                with self.subTest(forbidden=forbidden, doc_index=idx):
                    self.assertNotIn(forbidden, doc)

    def test_setup_memory_and_gotchas_sections_present(self) -> None:
        for phrase in ("## 首次使用：初始化", "## 记忆与数据", "## 踩坑提醒（Gotchas）", "--remember"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.skill)


if __name__ == "__main__":
    unittest.main()
