#!/usr/bin/env python3
"""HN daily report pipeline: fetch → summarize → topics → render → screenshot.

Every run gets its own directory under the output root and keeps all artifacts:
hn_data.json (raw stories + full bodies + full comment trees), summaries.json,
topics.json, report.html, report.md, report.png and run.json (manifest).

Progress goes to stderr. stdout ends with one `RESULT {...json...}` line; with
--emit-media-line a final `MEDIA:<png>` line is added for chat gateways that use it.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import fetch
import render
import screenshot
import summarize
import topics
from common import (
    DATA_FILE, HTML_FILE, MANIFEST_FILE, MARKDOWN_FILE, PNG_FILE, SUMMARIES_FILE, TOPICS_FILE,
    list_run_dirs, load_config, log, now_local, read_json, resolve_output_root, resolve_run_dir, run_stamp, write_json,
)
from llm import describe_backend

STEPS = ["fetch", "summarize", "topics", "render", "screenshot"]
MODULES = {"fetch": fetch, "summarize": summarize, "topics": topics, "render": render, "screenshot": screenshot}
OPTIONAL_STEPS = {"topics"}  # failures here never stop the pipeline


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate the Hacker News Chinese daily report.")
    parser.add_argument("--config", help="config TOML (default lookup: $HN_DAILY_CONFIG, ~/.config/hn-daily-report/config.toml, <skill>/config.toml)")
    parser.add_argument("--output-root", help="parent directory for run folders (default: output.root, ~/hn-daily)")
    parser.add_argument("--run-dir", help="reuse an existing run ('latest', a run name or a path) instead of starting a new one")
    parser.add_argument("--from", dest="from_step", choices=STEPS, help="start from this step (needs --run-dir for anything after fetch)")
    parser.add_argument("--to", dest="to_step", choices=STEPS, help="stop after this step (e.g. --to fetch when the agent summarizes directly)")
    parser.add_argument("--top-n", type=int, help="override fetch.top_n")
    parser.add_argument("--list", choices=sorted(fetch.STORY_LISTS), help="override fetch.list")
    parser.add_argument("--workers", type=int, help="override llm.parallel_workers")
    parser.add_argument("--no-topics", action="store_true", help="skip topic extraction")
    parser.add_argument("--no-screenshot", action="store_true", help="skip the PNG screenshot")
    parser.add_argument("--emit-media-line", action="store_true", help="print MEDIA:<png> as the very last stdout line")
    return parser.parse_args()


def apply_overrides(config: dict, args: argparse.Namespace) -> None:
    if args.top_n:
        config["fetch"]["top_n"] = args.top_n
    if args.list:
        config["fetch"]["list"] = args.list
    if args.workers:
        config["llm"]["parallel_workers"] = args.workers
    if args.no_topics:
        config["topics"]["enabled"] = False
    if args.no_screenshot:
        config["screenshot"]["enabled"] = False


def update_latest_link(root: Path, run_dir: Path) -> None:
    link = root / "latest"
    try:
        if link.is_symlink() or link.is_file():
            link.unlink()
        if not link.exists():
            link.symlink_to(run_dir.name, target_is_directory=True)
    except OSError as exc:  # e.g. Windows without symlink permission
        log(f"⚠️  cannot update latest link: {exc}")


def prune_runs(root: Path, keep: int, current: Path) -> list[str]:
    if keep <= 0:
        return []
    removed = []
    for old in list_run_dirs(root)[:-keep]:
        if old.resolve() == current.resolve():
            continue
        shutil.rmtree(old, ignore_errors=True)
        removed.append(old.name)
    if removed:
        log(f"🧹 pruned {len(removed)} old runs (output.keep_runs={keep})")
    return removed


def archive(run_dir: Path, config: dict) -> dict:
    cfg = config["archive"]
    result: dict = {}
    html_path = run_dir / HTML_FILE
    if cfg.get("dir") and html_path.exists():
        target_dir = Path(cfg["dir"]).expanduser()
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            target = target_dir / f"{run_dir.name}.html"
            shutil.copyfile(html_path, target)
            result["archived_html"] = str(target)
            log(f"📦 archived {target}")
        except OSError as exc:
            log(f"⚠️  archive failed: {exc}")
    hook = cfg.get("post_hook")
    if hook:
        env = os.environ.copy()
        env.update({
            "HN_DAILY_RUN_DIR": str(run_dir),
            "HN_DAILY_HTML": str(html_path),
            "HN_DAILY_MARKDOWN": str(run_dir / MARKDOWN_FILE),
            "HN_DAILY_PNG": str(run_dir / PNG_FILE),
            "HN_DAILY_DATA": str(run_dir / DATA_FILE),
        })
        try:
            proc = subprocess.run(hook, shell=True, env=env, capture_output=True, text=True, timeout=120)
            result["post_hook_exit"] = proc.returncode
            log(f"🔗 post_hook exit {proc.returncode}" + (f": {proc.stderr[:200]}" if proc.returncode else ""))
        except subprocess.TimeoutExpired:
            result["post_hook_exit"] = "timeout"
            log("⚠️  post_hook timed out (120s)")
    return result


def main() -> int:
    args = parse_args()
    config, config_path = load_config(args.config)
    apply_overrides(config, args)
    root = resolve_output_root(config, args.output_root)

    start_step = args.from_step or "fetch"
    end_step = args.to_step or STEPS[-1]
    if args.run_dir:
        run_dir = resolve_run_dir(args.run_dir, root)
        if not args.from_step:
            start_step = "summarize" if (run_dir / DATA_FILE).exists() else "fetch"
    else:
        if start_step != "fetch":
            log("❌ --from other than 'fetch' needs --run-dir")
            return 2
        run_dir = root / run_stamp(now_local(config))
    if STEPS.index(start_step) > STEPS.index(end_step):
        log(f"❌ --from {start_step} is after --to {end_step}")
        return 2
    run_dir.mkdir(parents=True, exist_ok=True)

    log(f"run dir: {run_dir}")
    log(f"config: {config_path or 'built-in defaults'} · llm: {describe_backend(config)}")

    existing_steps: dict = {}
    if args.run_dir and (run_dir / MANIFEST_FILE).exists():
        try:
            prev = read_json(run_dir / MANIFEST_FILE).get("steps") or {}
            existing_steps = {s: prev[s] for s in STEPS[:STEPS.index(start_step)] if s in prev}
        except Exception:  # noqa: BLE001
            pass

    manifest = {
        "run_dir": str(run_dir),
        "config_file": str(config_path) if config_path else None,
        "llm_backend": describe_backend(config),
        "started_at": now_local(config).isoformat(timespec="seconds"),
        "steps": existing_steps,
        "status": "running",
    }
    enabled = {
        "topics": config["topics"].get("enabled", True),
        "screenshot": config["screenshot"].get("enabled", True),
    }

    status = "ok"
    exit_code = 0
    for step in STEPS[STEPS.index(start_step):STEPS.index(end_step) + 1]:
        if not enabled.get(step, True):
            manifest["steps"][step] = {"status": "skipped"}
            continue
        if step == "summarize":  # stale downstream artifacts must not mix with a fresh run
            for name in (SUMMARIES_FILE, TOPICS_FILE):
                (run_dir / name).unlink(missing_ok=True)
        log(f"━━━ {step} ━━━")
        began = time.monotonic()
        try:
            result = MODULES[step].run(run_dir, config)
            manifest["steps"][step] = {"status": "ok", "seconds": round(time.monotonic() - began, 1), "result": result}
        except Exception as exc:  # noqa: BLE001
            manifest["steps"][step] = {"status": "failed", "seconds": round(time.monotonic() - began, 1), "error": str(exc)}
            log(f"❌ {step} failed: {exc}")
            if step in OPTIONAL_STEPS:
                continue
            if step == "screenshot":
                status, exit_code = "partial", 3  # HTML/Markdown/data are still valid
                break
            status, exit_code = "failed", 1
            break
        finally:
            write_json(run_dir / MANIFEST_FILE, manifest)

    if (run_dir / HTML_FILE).exists() and status != "failed":
        manifest["archive"] = archive(run_dir, config)
        if config["output"].get("update_latest_link", True):
            update_latest_link(root, run_dir)
        manifest["pruned"] = prune_runs(root, int(config["output"].get("keep_runs", 0) or 0), run_dir)

    files = {
        key: str(run_dir / name)
        for key, name in (("data", DATA_FILE), ("summaries", SUMMARIES_FILE), ("topics", TOPICS_FILE),
                          ("html", HTML_FILE), ("markdown", MARKDOWN_FILE), ("png", PNG_FILE))
        if (run_dir / name).exists()
    }
    manifest.update({"status": status, "finished_at": now_local(config).isoformat(timespec="seconds"), "files": files})
    write_json(run_dir / MANIFEST_FILE, manifest)

    log(f"━━━ done: {status} ━━━")
    print(json.dumps({"status": status, "run_dir": str(run_dir), "files": files}, ensure_ascii=False))
    if args.emit_media_line and "png" in files:
        print(f"MEDIA:{files['png']}")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
