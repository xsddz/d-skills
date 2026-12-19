"""Shared helpers: config loading, run directories, time handling, JSON IO."""

from __future__ import annotations

import copy
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

try:  # Python 3.11+
    import tomllib  # type: ignore[import-not-found]
except ModuleNotFoundError:  # pragma: no cover - Python 3.9 / 3.10
    try:
        import tomli as tomllib  # type: ignore[no-redef]
    except ModuleNotFoundError:
        tomllib = None  # type: ignore[assignment]

try:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
except ModuleNotFoundError:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]
    ZoneInfoNotFoundError = Exception  # type: ignore[assignment,misc]

SKILL_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = SKILL_DIR / "templates"
_XDG_CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", "~/.config")).expanduser()
USER_CONFIG_PATH = _XDG_CONFIG / "hn-daily-report" / "config.toml"
LOCAL_CONFIG_PATH = SKILL_DIR / "config.toml"
CONFIG_ENV = "HN_DAILY_CONFIG"
OUTPUT_ENV = "HN_DAILY_OUTPUT"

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
        "backend": "command",  # command | openai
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
    "archive": {
        "dir": "",
        "post_hook": "",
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


def load_toml(path: Path) -> dict:
    if tomllib is None:
        raise RuntimeError("Python < 3.11 needs the 'tomli' package to read TOML config: pip install tomli")
    with path.open("rb") as handle:
        return tomllib.load(handle)


def resolve_config_path(cli_path: Optional[str] = None) -> Optional[Path]:
    """--config > $HN_DAILY_CONFIG > ~/.config/hn-daily-report/config.toml > <skill>/config.toml."""
    if cli_path:
        path = Path(cli_path).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"config file not found: {path}")
        return path
    env_path = os.environ.get(CONFIG_ENV)
    if env_path:
        path = Path(env_path).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"${CONFIG_ENV} points to a missing file: {path}")
        return path
    for candidate in (USER_CONFIG_PATH, LOCAL_CONFIG_PATH):
        if candidate.is_file():
            return candidate
    return None


def load_config(cli_path: Optional[str] = None) -> tuple[dict, Optional[Path]]:
    path = resolve_config_path(cli_path)
    user = load_toml(path) if path else {}
    return deep_merge(DEFAULT_CONFIG, user), path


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
    raw = cli_root or os.environ.get(OUTPUT_ENV) or config["output"].get("root") or "~/hn-daily"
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
    return TEMPLATES_DIR / "newspaper.html"


# ---------------------------------------------------------------- json io

def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: Any, indent: Optional[int] = 2) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=indent), encoding="utf-8")
    os.replace(tmp, path)


def add_common_args(parser) -> None:
    parser.add_argument("--config", help="config TOML path (default: lookup chain, see references/configuration.md)")
    parser.add_argument("--run-dir", required=True, help="run directory that holds hn_data.json etc.")
