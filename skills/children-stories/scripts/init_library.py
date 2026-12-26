#!/usr/bin/env python3
"""Initialize a brand-new children-stories library directory.

Creates library.json, sources.json, stories.json, raw/, adapted/, and README.md.
Refuses to run if any formal state file already exists, so it can never overwrite
or reset an existing library.

Exit codes: 0 initialized, 1 refused or error.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.json"

PROFILES = {
    "prenatal": {
        "label": "胎教 / 孕期朗读",
        "word_count_range": [800, 1800],
        "reading_minutes": [3, 8],
        "parent_note_heading": "给爸爸妈妈的小批注",
    },
    "toddler": {
        "label": "0–3 岁低幼启蒙",
        "word_count_range": [400, 900],
        "reading_minutes": [2, 5],
        "parent_note_heading": "给爸爸妈妈的小批注",
    },
    "preschool": {
        "label": "3–6 岁睡前 / 亲子共读",
        "word_count_range": [1000, 2200],
        "reading_minutes": [5, 10],
        "parent_note_heading": "给大人的朗读小批注",
    },
    "early-reader": {
        "label": "6–10 岁共读 / 自主阅读",
        "word_count_range": [1500, 3500],
        "reading_minutes": [8, 15],
        "parent_note_heading": "共读与延伸提问",
    },
    "custom": {
        "label": "自定义受众档位",
        "word_count_range": [800, 2000],
        "reading_minutes": [4, 10],
        "parent_note_heading": "给大人的朗读小批注",
    },
}


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Bootstrap a new children-stories library directory.",
        epilog="Exit codes: 0 initialized, 1 refused (existing library files) or error.",
    )
    parser.add_argument("--library-dir", required=True, help="target directory to create")
    parser.add_argument("--profile", choices=sorted(PROFILES), default="preschool", help="default audience profile")
    parser.add_argument("--name", help="human-readable library title")
    parser.add_argument(
        "--remember",
        action="store_true",
        help="also save this library as the default in the skill's config.json",
    )
    args = parser.parse_args()

    base = Path(args.library_dir).expanduser().resolve()
    protected = [base / name for name in ("library.json", "sources.json", "stories.json")]
    existing = [p.name for p in protected if p.exists()]
    if existing:
        print(
            json.dumps(
                {"error": f"refusing to overwrite existing library files in {base}: {existing}"},
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 1

    preset = PROFILES[args.profile]
    now = utc_now()
    base.mkdir(parents=True, exist_ok=True)
    (base / "raw").mkdir(exist_ok=True)
    (base / "adapted").mkdir(exist_ok=True)

    library_meta = {
        "version": 1,
        "name": args.name or f"儿童故事库（{preset['label']}）",
        "audience_profile": args.profile,
        "word_count_range": preset["word_count_range"],
        "reading_minutes": preset["reading_minutes"],
        "parent_note_heading": preset["parent_note_heading"],
        "created_at": now,
    }
    if args.profile == "custom":
        library_meta["audience_notes"] = "请在此填写目标听众、语气节奏与选材红线"

    write_json(base / "library.json", library_meta)
    write_json(base / "sources.json", {"version": 1, "sources": []})
    write_json(base / "stories.json", {})

    readme = base / "README.md"
    if not readme.exists():
        readme.write_text(
            f"# {library_meta['name']}\n\n"
            f"- 目标受众档位：`{args.profile}`（{preset['label']}）\n"
            "- 下一步：先核验至少一个公版或开放授权来源版本，填入 `sources.json`（格式参考技能目录中的 `assets/sources.example.json`），再用 `scripts/validate_library.py` 校验。\n",
            encoding="utf-8",
        )

    if args.remember:
        write_json(CONFIG_PATH, {"library_dir": str(base)})

    print(
        json.dumps(
            {
                "status": "initialized",
                "library_dir": str(base),
                "audience_profile": args.profile,
                "remembered_in": str(CONFIG_PATH) if args.remember else None,
                "next_step": "Add at least one verified_source entry to sources.json before running validate_library.py",
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
