#!/usr/bin/env python3
"""HN daily report pipeline: fetch → summarize → topics → render → screenshot.

Every run gets its own directory under the data dir and keeps all artifacts:
hn_data.json (raw stories + full bodies + full comment trees), summaries.json,
topics.json, report.html, report.md, report.png and run.json (manifest).

With the default summarizer (`command`, an AI CLI configured in config.json) one
command runs the whole pipeline unattended. The summarizer is checked before the
fetch starts, so a missing AI command fails fast (exit 1) instead of after fetching.

With the optional `agent` summarizer the pipeline stops after fetch with status
`awaiting_summaries` (exit 4): the agent writes summaries.json / topics.json into the
run dir, then resumes with `--run-dir <dir> --from render`.

Progress goes to stderr. stdout ends with one JSON line summarizing status,
run_dir and produced file paths. Exit codes: 0 ok, 1 failed, 2 bad arguments,
3 only the screenshot failed, 4 awaiting agent-written summaries.
"""

from __future__ import annotations

import argparse
import json
import shutil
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
from llm import describe_backend, preflight

STEPS = ["fetch", "summarize", "topics", "render", "screenshot"]
MODULES = {"fetch": fetch, "summarize": summarize, "topics": topics, "render": render, "screenshot": screenshot}
OPTIONAL_STEPS = {"topics"}  # failures here never stop the pipeline


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate the Hacker News Chinese daily report.",
        epilog="Exit codes: 0 ok, 1 failed, 2 bad arguments, 3 screenshot failed (HTML/data valid), "
               "4 awaiting agent-written summaries.json/topics.json.",
    )
    parser.add_argument("--config", help="config.json path (default: <skill>/config.json if present, else built-in defaults)")
    parser.add_argument("--output-root", help="data dir that holds run folders (default: config data_dir, ~/hn-daily)")
    parser.add_argument("--run-dir", help="reuse an existing run ('latest', a run name or a path) instead of starting a new one")
    parser.add_argument("--from", dest="from_step", choices=STEPS, help="start from this step (needs --run-dir for anything after fetch)")
    parser.add_argument("--to", dest="to_step", choices=STEPS, help="stop after this step (e.g. --to fetch when the agent summarizes directly)")
    parser.add_argument("--top-n", type=int, help="override fetch.top_n")
    parser.add_argument("--list", choices=sorted(fetch.STORY_LISTS), help="override fetch.list")
    parser.add_argument("--workers", type=int, help="override llm.parallel_workers")
    parser.add_argument("--summarizer", choices=["command", "openai", "agent"],
                        help="override config summarizer for this run (agent = stop after fetch for agent-written summaries)")
    parser.add_argument("--no-topics", action="store_true", help="skip topic extraction")
    parser.add_argument("--no-screenshot", action="store_true", help="skip the PNG screenshot")
    return parser.parse_args()


def apply_overrides(config: dict, args: argparse.Namespace) -> None:
    if args.top_n:
        config["fetch"]["top_n"] = args.top_n
    if args.list:
        config["fetch"]["list"] = args.list
    if args.workers:
        config["llm"]["parallel_workers"] = args.workers
    if args.summarizer:
        config["llm"]["backend"] = args.summarizer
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


def _fail_early(message: str) -> int:
    log(f"❌ {message}")
    print(json.dumps({"status": "failed", "run_dir": None, "error": message, "files": {}}, ensure_ascii=False))
    return 1


def main() -> int:
    args = parse_args()
    try:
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
    except (FileNotFoundError, RuntimeError) as exc:
        return _fail_early(str(exc))

    if STEPS.index(start_step) > STEPS.index(end_step):
        log(f"❌ --from {start_step} is after --to {end_step}")
        return 2
    enabled = {
        "topics": config["topics"].get("enabled", True),
        "screenshot": config["screenshot"].get("enabled", True),
    }
    steps_to_run = STEPS[STEPS.index(start_step):STEPS.index(end_step) + 1]
    if any(s in steps_to_run and enabled.get(s, True) for s in ("summarize", "topics")):
        problem = preflight(config)
        if problem:
            return _fail_early(f"summarizer not usable ({describe_backend(config)}): {problem}")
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
    agent_mode = config["llm"].get("backend") == "agent"

    status = "ok"
    exit_code = 0
    for step in steps_to_run:
        if not enabled.get(step, True):
            manifest["steps"][step] = {"status": "skipped"}
            continue
        if agent_mode and step in ("summarize", "topics"):
            if step == "summarize" and not (run_dir / SUMMARIES_FILE).exists():
                manifest["steps"][step] = {"status": "awaiting_agent"}
                status, exit_code = "awaiting_summaries", 4
                log(f"⏸  summarizer=agent: write {SUMMARIES_FILE} (and {TOPICS_FILE}) into {run_dir}, "
                    f"then run: pipeline.py --run-dir {run_dir} --from render")
                write_json(run_dir / MANIFEST_FILE, manifest)
                break
            manifest["steps"][step] = {"status": "agent"}
            continue
        if step == "summarize":  # stale downstream artifacts must not mix with a fresh run
            for name in (SUMMARIES_FILE, TOPICS_FILE):
                (run_dir / name).unlink(missing_ok=True)
        elif step == "render":  # re-rendering invalidates any prior screenshot (and markdown if disabled)
            (run_dir / PNG_FILE).unlink(missing_ok=True)
            if not config["report"].get("markdown", True):
                (run_dir / MARKDOWN_FILE).unlink(missing_ok=True)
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

    if (run_dir / HTML_FILE).exists() and status not in ("failed", "awaiting_summaries"):
        if config["output"].get("update_latest_link", True):
            runs = list_run_dirs(root)
            if not runs or run_dir.resolve() == runs[-1].resolve():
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
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
