#!/usr/bin/env python3
"""Step 5 · Full-page PNG screenshot of report.html.

Engines:
- playwright: page.screenshot(full_page=True) — exact height, no cropping needed.
- chrome:     headless Chrome/Chromium CLI with a tall window, then trim the
              uniform bottom background (needs Pillow).
engine = "auto" tries Playwright first (bundled Chromium, then system Chrome), then the CLI.
"""

from __future__ import annotations

import argparse
import json
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

from common import HTML_FILE, PNG_FILE, add_common_args, load_config, log


class ScreenshotError(RuntimeError):
    pass


# ---------------------------------------------------------------- browser discovery

def _playwright_cache_dirs() -> list[Path]:
    home = Path.home()
    return [home / ".cache" / "ms-playwright", home / "Library" / "Caches" / "ms-playwright",
            home / "AppData" / "Local" / "ms-playwright"]


def find_chrome(configured: str = "auto") -> Optional[str]:
    """Absolute path from config → Playwright cache → OS install paths → PATH."""
    if configured and configured != "auto":
        if Path(configured).expanduser().is_file():
            return str(Path(configured).expanduser())
        log(f"⚠️  chrome_binary not found: {configured}, falling back to auto-detect", "screenshot")

    patterns = [
        "chromium-*/chrome-linux*/chrome",
        "chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium",
        "chromium-*/chrome-mac*/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing",
        "chromium-*/chrome-win*/chrome.exe",
        "chromium_headless_shell-*/chrome-*/chrome-headless-shell",
        "chromium_headless_shell-*/chrome-*/headless_shell",
        "chromium_headless_shell-*/chrome-*/chrome-headless-shell.exe",
    ]
    for cache in _playwright_cache_dirs():
        if cache.is_dir():
            for pattern in patterns:
                found = sorted(cache.glob(pattern))
                if found:
                    return str(found[-1])

    system = platform.system()
    if system == "Darwin":
        for app in (
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
        ):
            for candidate in (Path(app), Path.home() / app.lstrip("/")):
                if candidate.is_file():
                    return str(candidate)
    elif system == "Windows":
        for app in (
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        ):
            if Path(app).is_file():
                return app

    # PATH last: snap Chromium (/snap/bin) is confined and may fail to read/write files.
    for name in ("google-chrome", "google-chrome-stable", "chrome", "chromium", "chromium-browser", "microsoft-edge"):
        found = shutil.which(name)
        if found:
            if found.startswith("/snap/"):
                log("⚠️  using snap Chromium; if the screenshot fails see references/troubleshooting.md", "screenshot")
            return found
    return None


# ---------------------------------------------------------------- engines

def shoot_playwright(html_path: Path, png_path: Path, cfg: dict) -> str:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise ScreenshotError("playwright is not installed (pip install playwright)") from exc

    width = int(cfg.get("viewport_width", 1200))
    scale = float(cfg.get("device_scale_factor", 1))
    timeout_ms = int(cfg.get("timeout_seconds", 180)) * 1000
    configured = cfg.get("chrome_binary", "auto")
    attempts = []
    if configured and configured != "auto":
        attempts.append(("configured", {"executable_path": str(Path(configured).expanduser())}))
    attempts += [("bundled chromium", {}), ("system chrome", {"channel": "chrome"})]

    errors = []
    with sync_playwright() as p:
        for label, launch_kwargs in attempts:
            try:
                browser = p.chromium.launch(headless=True, **launch_kwargs)
            except Exception as exc:  # noqa: BLE001 - try the next browser
                errors.append(f"{label}: {str(exc).splitlines()[0][:160]}")
                continue
            try:
                page = browser.new_page(viewport={"width": width, "height": 1000}, device_scale_factor=scale)
                page.goto(html_path.resolve().as_uri(), wait_until="load", timeout=timeout_ms)
                page.screenshot(path=str(png_path), full_page=True, timeout=timeout_ms)
                return f"playwright ({label})"
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{label}: {str(exc).splitlines()[0][:160]}")
            finally:
                browser.close()
    raise ScreenshotError("playwright could not launch a browser: " + " | ".join(errors))


def shoot_chrome_cli(html_path: Path, png_path: Path, cfg: dict) -> str:
    chrome = find_chrome(cfg.get("chrome_binary", "auto"))
    if not chrome:
        raise ScreenshotError(
            "no Chrome/Chromium found; install Google Chrome, run `python3 -m playwright install chromium`, "
            "or set screenshot.chrome_binary"
        )
    width = int(cfg.get("viewport_width", 1200))
    height = int(cfg.get("max_height", 40000))
    cmd = [
        chrome, "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
        f"--force-device-scale-factor={cfg.get('device_scale_factor', 1)}",
        f"--window-size={width},{height}", f"--screenshot={png_path}", html_path.resolve().as_uri(),
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=int(cfg.get("timeout_seconds", 180)))
    except subprocess.TimeoutExpired as exc:
        raise ScreenshotError("chrome screenshot timed out") from exc
    if result.returncode != 0:
        raise ScreenshotError(f"chrome exit {result.returncode}: {result.stderr[:300]}")
    if not png_path.exists():
        raise ScreenshotError(f"chrome reported success but wrote no file ({chrome})")
    trim_bottom(png_path, height)
    return f"chrome-cli ({chrome})"


def trim_bottom(png_path: Path, window_height: int, tolerance: int = 6, margin: int = 40) -> None:
    """Trim the uniform background below the content. The bottom row's colour is taken
    as background, so this works for any template palette."""
    try:
        from PIL import Image
    except ImportError:
        log("⚠️  Pillow not installed; the PNG keeps the empty area below the page", "screenshot")
        return
    with Image.open(png_path) as img:
        rgb = img.convert("RGB")
        width, height = rgb.size
        pixels = rgb.load()
        xs = list(range(0, width, max(1, width // 32)))
        bg = pixels[width // 2, height - 1]

        def is_bg(y: int) -> bool:
            return all(max(abs(a - b) for a, b in zip(pixels[x, y], bg)) <= tolerance for x in xs)

        y = height - 1
        while y > 0 and is_bg(y):
            y -= 1
        if y >= height - 2:
            log(f"⚠️  content reaches the bottom of the {window_height}px window; raise screenshot.max_height", "screenshot")
            return
        crop_h = min(height, y + 1 + margin)
        rgb.crop((0, 0, width, crop_h)).save(png_path, optimize=True)
        log(f"trimmed {height}px → {crop_h}px", "screenshot")


def verify_png(png_path: Path) -> dict:
    if not png_path.exists() or png_path.stat().st_size == 0:
        raise ScreenshotError(f"screenshot missing or empty: {png_path}")
    info = {"path": str(png_path), "bytes": png_path.stat().st_size}
    try:
        from PIL import Image
        with Image.open(png_path) as img:
            img.verify()
        with Image.open(png_path) as img:
            info["width"], info["height"] = img.size
        if info["height"] < 400:
            raise ScreenshotError(f"screenshot is suspiciously small ({info['width']}x{info['height']}); likely an error page")
    except ImportError:
        pass
    return info


def take_screenshot(html_path: Path, png_path: Path, config: dict) -> dict:
    cfg = config["screenshot"]
    engine = cfg.get("engine", "auto")
    if png_path.exists():
        png_path.unlink()  # never let a stale file pass as a fresh screenshot

    errors = []
    engines = {"playwright": [shoot_playwright], "chrome": [shoot_chrome_cli]}.get(
        engine, [shoot_playwright, shoot_chrome_cli]
    )
    for shoot in engines:
        try:
            used = shoot(html_path, png_path, cfg)
            info = verify_png(png_path)
            info["engine"] = used
            log(f"✅ {png_path.name} {info.get('width', '?')}x{info.get('height', '?')} via {used}", "screenshot")
            return info
        except ScreenshotError as exc:
            errors.append(str(exc))
            log(f"⚠️  {exc}", "screenshot")
            if png_path.exists():
                png_path.unlink()
    raise ScreenshotError("all screenshot engines failed: " + " || ".join(errors))


def run(run_dir: Path, config: dict) -> dict:
    html_path = run_dir / HTML_FILE
    if not html_path.exists():
        raise FileNotFoundError(f"{html_path} not found; run the render step first")
    return take_screenshot(html_path, run_dir / PNG_FILE, config)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_common_args(parser)
    args = parser.parse_args()
    config, _ = load_config(args.config)
    print(json.dumps(run(Path(args.run_dir).expanduser().resolve(), config), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
