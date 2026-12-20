"""Shared helpers: config loading, run directories, time handling, JSON IO.

Configuration model (see references/configuration.md):
- `config.json` in the skill directory holds the few per-machine settings collected
  during first-use setup (data_dir, summarizer, timezone, title). It is optional:
  without it every default applies and summaries are written by the agent.
- Everything else is an internal default; power users may override any internal key
  through the optional `advanced` object in config.json.
- Per-run choices (how many stories, skip screenshot, ...) are CLI flags.
"""

from __future__ import annotations

import copy
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

try:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
except ModuleNotFoundError:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]
    ZoneInfoNotFoundError = Exception  # type: ignore[assignment,misc]

SKILL_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = SKILL_DIR / "assets"
CONFIG_PATH = SKILL_DIR / "config.json"
SUMMARIZERS = ("agent", "command", "openai")

RUN_DIR_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}-\d{6}$")

# File names inside one run directory.
DATA_FILE = "hn_data.json"
SUMMARIES_FILE = "summaries.json"
TOPICS_FILE = "topics.json"
HTML_FILE = "report.html"
MARKDOWN_FILE = "report.md"
PNG_FILE = "report.png"
MANIFEST_FILE = "run.json"

DEFAULT_CONFIG: dict[str, Any] = {
    "llm": {
        "backend": "agent",  # agent | command | openai
        "timeout_seconds": 300,
        "parallel_workers": 2,
        "max_retries": 2,
        "command": {
            "argv": ["claude", "-p"],
            "prompt_mode": "stdin",  # stdin | file | arg
            "strip_first_line": False,
            "env": {},
        },
        "openai": {
            "base_url": "https://api.openai.com/v1",
            "model": "",
            "api_key_env": "OPENAI_API_KEY",
            "temperature": 0.3,
            "extra_headers": {},
            "extra_body": {},
        },
    },
    "fetch": {
        "list": "topstories",
        "top_n": 30,
        "comment_source": "auto",  # auto (Algolia + Firebase fallback) | firebase | algolia
        "story_concurrency": 8,
        "comment_concurrency": 10,
        "hn_timeout": 10,
        "algolia_timeout": 30,
        "url_timeout": 20,
        "user_agent": "Mozilla/5.0 (compatible; hn-daily-report/5.0)",
    },
    "content": {
        "skip_url_domains": [
            "github.com", "gitlab.com", "youtube.com", "youtu.be", "twitter.com", "x.com",
        ],
        "skip_url_extensions": [".pdf", ".zip", ".tar.gz", ".dmg", ".exe"],
    },
    "summarize": {
        "summary_chars": 250,
        "comments_summary_count": 5,
        "max_prompt_chars": 0,  # 0 = unlimited
    },
    "topics": {
        "enabled": True,
        "count": 3,
        "timeout_seconds": 120,
    },
    "report": {
        "title": "The Hacker Daily",
        "timezone": "Asia/Shanghai",
        "timezone_label": "",
        "show_lunar": True,
        "template": "",
        "markdown": True,
        "footer": "news.ycombinator.com",
    },
    "screenshot": {
        "enabled": True,
        "engine": "auto",  # auto | playwright | chrome
        "chrome_binary": "auto",
        "viewport_width": 1200,
        "max_height": 40000,
        "device_scale_factor": 1,
        "timeout_seconds": 180,
    },
    "output": {
        "root": "~/hn-daily",
        "keep_runs": 0,  # 0 = keep every run
        "update_latest_link": True,
    },
}

TIMEZONE_LABELS = {
    "Asia/Shanghai": "北京时间",
    "Asia/Chongqing": "北京时间",
    "Asia/Hong_Kong": "香港时间",
    "Asia/Taipei": "台北时间",
    "Asia/Tokyo": "东京时间",
    "UTC": "UTC",
}


def log(msg: str, tag: str = "") -> None:
    prefix = f"[{datetime.now().strftime('%H:%M:%S')}]"
    if tag:
        prefix += f" [{tag}]"
    print(f"{prefix} {msg}", file=sys.stderr, flush=True)


# ---------------------------------------------------------------- config

def deep_merge(base: dict, override: dict) -> dict:
    result = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def load_user_config(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"invalid config file {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise RuntimeError(f"config file {path} must contain a JSON object")
    return data


def apply_user_config(user: dict) -> dict:
    """Map the small user-facing config.json onto the internal defaults."""
    config = copy.deepcopy(DEFAULT_CONFIG)
    if user.get("data_dir"):
        config["output"]["root"] = str(user["data_dir"])
    if user.get("timezone"):
        config["report"]["timezone"] = str(user["timezone"])
    if user.get("title"):
        config["report"]["title"] = str(user["title"])
    summarizer = user.get("summarizer", "agent")
    if summarizer not in SUMMARIZERS:
        raise RuntimeError(f"config.json summarizer must be one of {list(SUMMARIZERS)}, got {summarizer!r}")
    config["llm"]["backend"] = summarizer
    if user.get("command"):
        config["llm"]["command"]["argv"] = user["command"]
    if isinstance(user.get("openai"), dict):
        config["llm"]["openai"] = deep_merge(config["llm"]["openai"], user["openai"])
    if isinstance(user.get("advanced"), dict):
        config = deep_merge(config, user["advanced"])
    return config


def load_config(cli_path: Optional[str] = None) -> tuple[dict, Optional[Path]]:
    """--config <file> > <skill>/config.json > built-in defaults (agent writes summaries)."""
    if cli_path:
        path = Path(cli_path).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"config file not found: {path}")
    elif CONFIG_PATH.is_file():
        path = CONFIG_PATH
    else:
        return copy.deepcopy(DEFAULT_CONFIG), None
    return apply_user_config(load_user_config(path)), path


# ---------------------------------------------------------------- time

def get_tz(name: str):
    if name and ZoneInfo is not None:
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            log(f"⚠️  unknown timezone {name!r}, falling back to UTC+8")
    return timezone(timedelta(hours=8))


def tz_label(config: dict) -> str:
    report = config["report"]
    if report.get("timezone_label"):
        return report["timezone_label"]
    return TIMEZONE_LABELS.get(report.get("timezone", ""), report.get("timezone", "") or "UTC+8")


def now_local(config: dict) -> datetime:
    return datetime.now(get_tz(config["report"].get("timezone", "")))


def parse_fetch_time(data: dict) -> Optional[datetime]:
    """Read fetch_time as ISO 8601; also accept legacy 'YYYY-MM-DD HH:MM:SS 北京时间'."""
    raw = str(data.get("fetch_time") or "").strip()
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        pass
    match = re.match(r"^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})", raw)
    if match:
        try:
            naive = datetime.fromisoformat(f"{match.group(1)}T{match.group(2)}")
            return naive.replace(tzinfo=timezone(timedelta(hours=8)))
        except ValueError:
            return None
    return None


def run_stamp(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d-%H%M%S")


# ---------------------------------------------------------------- paths

def resolve_output_root(config: dict, cli_root: Optional[str] = None) -> Path:
    raw = cli_root or config["output"].get("root") or "~/hn-daily"
    return Path(raw).expanduser().resolve()


def list_run_dirs(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    return sorted(p for p in root.iterdir() if p.is_dir() and not p.is_symlink() and RUN_DIR_PATTERN.match(p.name))


def resolve_run_dir(spec: str, root: Path) -> Path:
    """Accept 'latest', a run name (YYYY-MM-DD-HHMMSS) or a path."""
    if spec in ("", "latest"):
        latest = root / "latest"
        if latest.exists():
            return latest.resolve()
        runs = list_run_dirs(root)
        if not runs:
            raise FileNotFoundError(f"no runs found under {root}")
        return runs[-1]
    candidate = Path(spec).expanduser()
    if candidate.is_dir():
        return candidate.resolve()
    if (root / spec).is_dir():
        return (root / spec).resolve()
    raise FileNotFoundError(f"run directory not found: {spec}")


def template_path(config: dict) -> Path:
    custom = config["report"].get("template")
    if custom:
        path = Path(custom).expanduser()
        if not path.is_absolute():
            path = SKILL_DIR / path
        return path
    return ASSETS_DIR / "newspaper.html"


# ---------------------------------------------------------------- json io

def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: Any, indent: Optional[int] = 2) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=indent), encoding="utf-8")
    os.replace(tmp, path)


def add_common_args(parser) -> None:
    parser.add_argument("--config", help="config.json path (default: <skill>/config.json if present, else built-in defaults)")
    parser.add_argument("--run-dir", required=True, help="run directory that holds hn_data.json etc.")
