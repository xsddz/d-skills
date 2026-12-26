#!/usr/bin/env python3
"""Regression and contract tests for hn-daily-report."""

from __future__ import annotations

import datetime
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import common  # noqa: E402
import llm  # noqa: E402
import render  # noqa: E402
import summarize  # noqa: E402


class LLMTests(unittest.TestCase):
    def test_extract_json_with_unescaped_quotes_and_newlines(self) -> None:
        raw = (
            'prefix {"id": 42, "title_zh": "测试 "标题"", '
            '"summary": "第一行\n第二行 "引用" 结束", '
            '"comments_summary": ["观点 "A"", "观点 B"]} trailing'
        )
        obj = llm.extract_json_object(raw)
        self.assertEqual(obj["id"], 42)
        self.assertIn("「标题」", obj["title_zh"])
        self.assertIn("「引用」", obj["summary"])
        self.assertIn("「A」", obj["comments_summary"][0])

    def test_extract_fenced_json(self) -> None:
        fenced = 'Sure:\n```json\n{"topics": ["数据库", "编译器", "安全"]}\n```\n'
        self.assertEqual(llm.extract_json_object(fenced)["topics"], ["数据库", "编译器", "安全"])

    def test_command_backend_stdin_file_arg_and_strip_first_line(self) -> None:
        stdin_cfg = common.deep_merge(common.DEFAULT_CONFIG, {
            "llm": {
                "backend": "command",
                "command": {
                    "argv": [sys.executable, "-c", "import sys; print(sys.stdin.read())"],
                    "prompt_mode": "stdin",
                },
            }
        })
        self.assertEqual(llm.call_llm("hello-stdin", stdin_cfg).strip(), "hello-stdin")

        file_cfg = common.deep_merge(common.DEFAULT_CONFIG, {
            "llm": {
                "backend": "command",
                "command": {
                    "argv": [
                        sys.executable, "-c",
                        "import sys; print('HEADER'); print(open(sys.argv[1], encoding='utf-8').read())",
                        "{prompt_file}",
                    ],
                    "prompt_mode": "file",
                    "strip_first_line": True,
                },
            }
        })
        self.assertEqual(llm.call_llm("hello-file", file_cfg).strip(), "hello-file")

        arg_cfg = common.deep_merge(common.DEFAULT_CONFIG, {
            "llm": {
                "backend": "command",
                "command": {
                    "argv": [sys.executable, "-c", "import sys; print(sys.argv[1])", "{prompt}"],
                    "prompt_mode": "arg",
                },
            }
        })
        self.assertEqual(llm.call_llm("hello-arg", arg_cfg).strip(), "hello-arg")

    def test_openai_backend_loopback_and_auth(self) -> None:
        try:
            import requests  # noqa: F401
        except ImportError:
            self.skipTest("requests not installed in this Python")

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def do_POST(self):
                if self.headers.get("Authorization") != "Bearer unit-test-key":
                    self.send_response(401)
                    self.end_headers()
                    return
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))).decode("utf-8"))
                resp = json.dumps({
                    "choices": [{"message": {"content": json.dumps({"echo_model": body["model"]})}}]
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        prev_key = os.environ.get("TEST_HN_UNIT_KEY")
        os.environ["TEST_HN_UNIT_KEY"] = "unit-test-key"
        try:
            cfg = common.deep_merge(common.DEFAULT_CONFIG, {
                "llm": {
                    "backend": "openai",
                    "openai": {
                        "base_url": f"http://127.0.0.1:{port}/v1",
                        "model": "mock-model",
                        "api_key_env": "TEST_HN_UNIT_KEY",
                    },
                }
            })
            out = llm.call_llm("ping", cfg)
            self.assertEqual(json.loads(out)["echo_model"], "mock-model")
        finally:
            server.shutdown()
            server.server_close()
            if prev_key is None:
                os.environ.pop("TEST_HN_UNIT_KEY", None)
            else:
                os.environ["TEST_HN_UNIT_KEY"] = prev_key


class RenderAndContextTests(unittest.TestCase):
    def test_lunar_solar_term_only_on_exact_day(self) -> None:
        if render.cnlunar is None:
            self.skipTest("cnlunar not installed in this Python")
        mangzhong = render.lunar_string(datetime.date(2026, 6, 5))
        regular = render.lunar_string(datetime.date(2026, 6, 6))
        self.assertIn("芒种", mangzhong)
        self.assertNotIn("·", regular)

    def test_render_html_and_markdown_self_post_and_empty_comments(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            data = {
                "schema_version": 2,
                "fetch_time": "2026-12-18T16:00:51+08:00",
                "fetch_time_display": "2026-12-18 16:00:51 北京时间",
                "articles": [
                    {
                        "rank": 1,
                        "id": 1001,
                        "title": "External Story",
                        "url": "https://example.com/post",
                        "hn_url": "https://news.ycombinator.com/item?id=1001",
                        "score": 320,
                        "by": "alice",
                        "descendants": 45,
                        "article_body": "Full body text.",
                        "body_status": "ok",
                        "comments": [
                            {"id": 2001, "parent": 1001, "author": "bob", "time": 1700000000,
                             "text": "Top comment", "text_html": "Top comment", "kids": [2002],
                             "deleted": False, "dead": False, "depth": 0},
                            {"id": 2002, "parent": 2001, "author": "carol", "time": 1700000060,
                             "text": "Nested reply", "text_html": "Nested reply", "kids": [],
                             "deleted": False, "dead": False, "depth": 1},
                        ],
                    },
                    {
                        "rank": 2,
                        "id": 1002,
                        "title": "Ask HN: Self Post",
                        "url": "https://news.ycombinator.com/item?id=1002",
                        "hn_url": "https://news.ycombinator.com/item?id=1002",
                        "score": 88,
                        "by": "dave",
                        "descendants": 12,
                        "article_body": "Question text",
                        "body_status": "self_post",
                        "comments": [],
                    },
                ],
            }
            summaries = [
                {"id": 1001, "title_zh": "外部文章", "summary": "核心摘要。", "comments_summary": ["观点一"]},
                {"id": 1002, "title_zh": "讨论：自述帖", "summary": "提问摘要。", "comments_summary": []},
            ]
            common.write_json(run_dir / common.DATA_FILE, data)
            common.write_json(run_dir / common.SUMMARIES_FILE, summaries)
            common.write_json(run_dir / common.TOPICS_FILE, {"topics": ["开源", "安全", "系统"]})

            res = render.run(run_dir, common.DEFAULT_CONFIG)
            html_text = Path(res["html"]).read_text(encoding="utf-8")
            md_text = Path(res["markdown"]).read_text(encoding="utf-8")

            self.assertIn("第 160051 期", html_text)
            self.assertIn("tier-headline", html_text)
            self.assertIn("tier-lead", html_text)
            # Only external story gets 访问原文; self-post gets only 查看讨论
            self.assertEqual(html_text.count("访问原文"), 1)
            self.assertEqual(html_text.count("查看讨论"), 2)
            # Empty comments_summary omits the .comments block
            self.assertEqual(html_text.count('class="comments"'), 1)
            self.assertIn("聚焦：开源 · 安全 · 系统", md_text)

            # story_context reconstructs nested thread cleanly
            proc = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS / "story_context.py"),
                 "--data", str(run_dir / common.DATA_FILE), "--rank", "1", "--format", "json"],
                check=False, capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            ctx = json.loads(proc.stdout)
            self.assertEqual(len(ctx["comments"]["tree"]), 1)
            self.assertEqual(ctx["comments"]["tree"][0]["children"][0]["author"], "carol")

    def test_validate_summary_strips_placeholder_comments(self) -> None:
        v = summarize.make_validator(10, 5)({
            "id": "10",
            "title_zh": "标题",
            "summary": "摘要",
            "comments_summary": ["真实观点", "讨论较少", "暂无评论"],
        })
        self.assertEqual(v["id"], 10)
        self.assertEqual(v["comments_summary"], ["真实观点"])

    def test_parse_fetch_time_iso_and_legacy(self) -> None:
        self.assertIsNotNone(common.parse_fetch_time({"fetch_time": "2026-12-18T19:45:30+08:00"}))
        self.assertIsNotNone(common.parse_fetch_time({"fetch_time": "2026-05-26 21:10:15 北京时间"}))


class ConfigAndPipelineTests(unittest.TestCase):
    def test_defaults_without_config_use_command_summarizer(self) -> None:
        cfg = common.apply_user_config({})
        self.assertEqual(cfg["llm"]["backend"], "command")
        self.assertEqual(cfg["llm"]["command"]["argv"], ["claude", "-p"])
        self.assertEqual(cfg["output"]["root"], "~/hn-daily")

    def test_missing_ai_command_fails_fast_before_fetch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path = root / "config.json"
            cfg_path.write_text(json.dumps({
                "data_dir": str(root / "data"),
                "summarizer": "command",
                "command": ["definitely-not-an-installed-ai-cli"],
            }), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS / "pipeline.py"), "--config", str(cfg_path)],
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(proc.returncode, 1)
            result = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertEqual(result["status"], "failed")
            self.assertIn("AI command not found", result["error"])
            self.assertFalse((root / "data").exists(), "no run dir should be created when preflight fails")

    def test_user_config_json_maps_onto_internal_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps({
                "data_dir": "/tmp/hn-test-data",
                "summarizer": "command",
                "command": "di ask --no-session",
                "timezone": "UTC",
                "title": "Daily HN",
                "advanced": {"llm": {"parallel_workers": 5}, "report": {"show_lunar": False}},
            }), encoding="utf-8")
            cfg, used = common.load_config(str(path))
        self.assertEqual(used, path)
        self.assertEqual(cfg["output"]["root"], "/tmp/hn-test-data")
        self.assertEqual(cfg["llm"]["backend"], "command")
        self.assertEqual(cfg["llm"]["command"]["argv"], "di ask --no-session")
        self.assertEqual(cfg["llm"]["parallel_workers"], 5)
        self.assertEqual(cfg["report"]["title"], "Daily HN")
        self.assertFalse(cfg["report"]["show_lunar"])
        # Array form remains supported too, and malformed quotes fail cleanly in preflight
        array_cfg = common.apply_user_config({"command": ["di", "ask", "--no-session"]})
        self.assertEqual(array_cfg["llm"]["command"]["argv"], ["di", "ask", "--no-session"])
        bad_quote_cfg = common.apply_user_config({"command": "di ask 'unclosed"})
        self.assertIn("invalid `command`", llm.preflight(bad_quote_cfg) or "")

    def test_invalid_summarizer_is_rejected(self) -> None:
        with self.assertRaises(RuntimeError):
            common.apply_user_config({"summarizer": "gpt"})

    def test_unknown_config_key_fails_cleanly_as_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg_path.write_text(json.dumps({"output_dir": "/tmp/typo"}), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS / "pipeline.py"), "--config", str(cfg_path)],
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(proc.returncode, 1)
            self.assertNotIn("Traceback", proc.stderr)
            result = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertEqual(result["status"], "failed")
            self.assertIn("unknown key", result["error"])

    def test_rerender_old_run_clears_stale_png_and_preserves_latest_link(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old_run = root / "2026-12-19-100000"
            new_run = root / "2026-12-20-100000"
            new_run.mkdir(parents=True)
            (root / "latest").symlink_to(new_run.name, target_is_directory=True)

            data = {
                "schema_version": 2,
                "fetch_time": "2026-12-19T10:00:00+08:00",
                "articles": [
                    {"rank": 1, "id": 1, "title": "A", "url": "https://example.com/a",
                     "hn_url": "https://news.ycombinator.com/item?id=1", "score": 10, "by": "u",
                     "descendants": 0, "article_body": "x", "body_status": "ok", "comments": []},
                ],
            }
            common.write_json(old_run / common.DATA_FILE, data)
            common.write_json(old_run / common.SUMMARIES_FILE, [
                {"id": 1, "title_zh": "甲", "summary": "摘要甲", "comments_summary": ["  ", "有效观点"]},
            ])
            (old_run / common.PNG_FILE).write_bytes(b"stale-png")

            cfg_path = root / "config.json"
            cfg_path.write_text(json.dumps({
                "data_dir": str(root),
                "summarizer": "command",
                "command": ["definitely-not-installed-ai-cli"],
            }), encoding="utf-8")

            # --from topics --no-topics skips preflight even when AI CLI is missing, and --no-screenshot drops stale png
            proc = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS / "pipeline.py"), "--config", str(cfg_path),
                 "--run-dir", old_run.name, "--from", "topics", "--no-topics", "--no-screenshot"],
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            result = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertNotIn("png", result["files"])
            self.assertFalse((old_run / common.PNG_FILE).exists())
            self.assertEqual((root / "latest").resolve(), new_run.resolve())
            html_text = (old_run / common.HTML_FILE).read_text(encoding="utf-8")
            self.assertEqual(html_text.count("<li>"), 1)

    def test_agent_mode_pauses_then_renders_after_agent_writes_summaries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = root / "2026-12-20-100000"
            data = {
                "schema_version": 2,
                "fetch_time": "2026-12-20T10:00:00+08:00",
                "articles": [
                    {"rank": 1, "id": 1, "title": "A", "url": "https://example.com/a",
                     "hn_url": "https://news.ycombinator.com/item?id=1", "score": 10, "by": "u",
                     "descendants": 0, "article_body": "x", "body_status": "ok", "comments": []},
                    {"rank": 2, "id": 2, "title": "B", "url": "https://example.com/b",
                     "hn_url": "https://news.ycombinator.com/item?id=2", "score": 5, "by": "v",
                     "descendants": 0, "article_body": "y", "body_status": "ok", "comments": []},
                ],
            }
            common.write_json(run_dir / common.DATA_FILE, data)
            cfg_path = root / "config.json"
            cfg_path.write_text(json.dumps({"data_dir": str(root), "summarizer": "agent"}), encoding="utf-8")
            base = [sys.executable, "-B", str(SCRIPTS / "pipeline.py"), "--config", str(cfg_path),
                    "--run-dir", str(run_dir), "--no-screenshot"]

            paused = subprocess.run(base, capture_output=True, text=True)
            self.assertEqual(paused.returncode, 4, paused.stderr)
            self.assertEqual(json.loads(paused.stdout.strip().splitlines()[-1])["status"], "awaiting_summaries")

            # Agent writes only one of two summaries -> render must refuse and name the missing id
            common.write_json(run_dir / common.SUMMARIES_FILE, [
                {"id": 1, "title_zh": "甲", "summary": "摘要甲", "comments_summary": []},
            ])
            incomplete = subprocess.run(base + ["--from", "render"], capture_output=True, text=True)
            self.assertEqual(incomplete.returncode, 1)
            self.assertIn("no summary for story ids [2]", incomplete.stderr)

            common.write_json(run_dir / common.SUMMARIES_FILE, [
                {"id": 1, "title_zh": "甲", "summary": "摘要甲", "comments_summary": []},
                {"id": 2, "title_zh": "乙", "summary": "摘要乙", "comments_summary": ["观点"]},
            ])
            done = subprocess.run(base + ["--from", "render"], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertTrue((run_dir / common.HTML_FILE).exists())


class ContractTests(unittest.TestCase):
    def test_no_gateway_publishing_or_private_coupling(self) -> None:
        files = [
            ROOT / "SKILL.md",
            ROOT / "assets" / "config.example.json",
            *sorted((ROOT / "references").glob("*.md")),
            *sorted((ROOT / "scripts").glob("*.py")),
        ]
        for forbidden in ("Hermes", "hermes", "notepub", "dingzhihao", "/root/.hermes", "MEDIA:", "post_hook",
                          "config.toml", "tomli", "templates/"):
            for path in files:
                text = path.read_text(encoding="utf-8")
                with self.subTest(forbidden=forbidden, file=str(path.relative_to(ROOT))):
                    self.assertNotIn(forbidden, text)


if __name__ == "__main__":
    unittest.main()
