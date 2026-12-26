#!/usr/bin/env python3
"""Regression tests for fetch_source.py (plain text, gzip, HTML, cache, extract)."""

from __future__ import annotations

import gzip
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
FETCH = SCRIPTS / "fetch_source.py"

SAMPLE_BOOK = (
    "\ufeffThe Project Gutenberg eBook of Three Hundred Aesop's Fables\n"
    "Translator: George Fyler Townsend\n"
    "Release Date: Public Domain\n"
    "\n"
    "CONTENTS\n"
    "THE CROW AND THE PITCHER\n"
    "THE FOX AND THE GRAPES\n"
    "\n"
    "THE CROW AND THE PITCHER\n"
    "A Crow perishing with thirst saw a pitcher.\n"
    "He dropped pebbles one by one until the water rose.\n"
    "Necessity is the mother of invention.\n"
    "\n"
    "THE FOX AND THE GRAPES\n"
    "A Fox saw ripe grapes hanging high.\n"
)

SAMPLE_HTML = (
    "<!doctype html><html><head><title>Fable</title><script>ignore()</script></head>"
    "<body><nav>Site Nav</nav><article><h1>守株待兔</h1>"
    "<p>宋人有耕者，田中有株。</p><p>兔走触株，折颈而死。</p></article></body></html>"
)


class FetchSourceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.hits: list[str] = []
        hits = self.hits

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def do_GET(self):
                hits.append(self.path)
                if self.path == "/book.txt":
                    payload = gzip.compress(SAMPLE_BOOK.encode("utf-8"))
                    self.send_response(200)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.send_header("Content-Encoding", "gzip")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                elif self.path == "/story.html":
                    payload = SAMPLE_HTML.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                else:
                    self.send_response(404)
                    self.end_headers()

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

        self.tmp = tempfile.TemporaryDirectory()
        self.lib = Path(self.tmp.name) / "lib"
        (self.lib / "raw").mkdir(parents=True)
        (self.lib / "sources.json").write_text(
            json.dumps(
                {
                    "version": 1,
                    "sources": [
                        {
                            "id": "gutenberg-21",
                            "title": "Three Hundred Aesop's Fables",
                            "author": "Aesop",
                            "translator": "George Fyler Townsend",
                            "source_name": "Project Gutenberg",
                            "catalog_url": f"http://127.0.0.1:{self.port}/ebook",
                            "text_url": f"http://127.0.0.1:{self.port}/book.txt",
                            "language": "en",
                            "license": "Public Domain",
                            "status": "verified_source",
                        }
                    ],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def run_fetch(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-B", str(FETCH), *args],
            check=False,
            capture_output=True,
            text=True,
        )

    def test_head_search_read_extract_and_cache_reuse(self) -> None:
        head = self.run_fetch("head", "--library-dir", str(self.lib), "--source", "gutenberg-21", "--lines", "4")
        self.assertEqual(head.returncode, 0, head.stderr)
        self.assertIn("George Fyler Townsend", head.stdout)
        self.assertNotIn("\ufeff", head.stdout)

        search = self.run_fetch(
            "search", "--library-dir", str(self.lib), "--source", "gutenberg-21", "--query", "Crow and the Pitcher"
        )
        self.assertEqual(search.returncode, 0, search.stderr)
        self.assertIn("     9>| THE CROW AND THE PITCHER", search.stdout)

        read = self.run_fetch(
            "read", "--library-dir", str(self.lib), "--source", "gutenberg-21", "--start", "9", "--end", "12"
        )
        self.assertEqual(read.returncode, 0, read.stderr)
        self.assertIn("Necessity is the mother of invention.", read.stdout)

        # Cache must have served search and read without hitting HTTP again.
        self.assertEqual(self.hits, ["/book.txt"])

        out = self.lib / "raw" / "crow-and-pitcher.en.md"
        ext = self.run_fetch(
            "extract",
            "--library-dir", str(self.lib),
            "--source", "gutenberg-21",
            "--start", "9",
            "--end", "12",
            "--title", "The Crow and the Pitcher",
            "--locator", "THE CROW AND THE PITCHER",
            "--story-key", "gutenberg-21::the-crow-and-the-pitcher",
            "--output", str(out),
        )
        self.assertEqual(ext.returncode, 0, ext.stderr)
        summary = json.loads(ext.stdout)
        self.assertEqual(summary["status"], "extracted")
        self.assertEqual(summary["lines"], [9, 12])
        saved = out.read_text(encoding="utf-8")
        self.assertIn('translator: "George Fyler Townsend"', saved)
        self.assertIn('story_key: "gutenberg-21::the-crow-and-the-pitcher"', saved)
        self.assertIn("He dropped pebbles one by one until the water rose.", saved)

        # Refuses overwrite by default.
        dup = self.run_fetch(
            "extract",
            "--library-dir", str(self.lib),
            "--source", "gutenberg-21",
            "--start", "9",
            "--end", "12",
            "--output", str(out),
        )
        self.assertEqual(dup.returncode, 1)
        self.assertIn("refusing to overwrite", dup.stderr)

    def test_adhoc_html_url_strips_scripts_and_nav(self) -> None:
        url = f"http://127.0.0.1:{self.port}/story.html"
        res = self.run_fetch("head", "--url", url, "--lines", "20", "--refresh")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("守株待兔", res.stdout)
        self.assertIn("宋人有耕者，田中有株。", res.stdout)
        self.assertNotIn("ignore()", res.stdout)
        self.assertNotIn("Site Nav", res.stdout)

    def test_rejects_non_http_url(self) -> None:
        res = self.run_fetch("head", "--url", "file:///etc/hosts")
        self.assertEqual(res.returncode, 1)
        self.assertIn("only http(s) URLs are supported", res.stderr)


if __name__ == "__main__":
    unittest.main()
