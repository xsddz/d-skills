"""Unified LLM access: shell-free CLI command backend or OpenAI-compatible HTTP backend.

Also contains a tolerant JSON-object extractor for model output.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlparse

from common import log


class LLMError(RuntimeError):
    """LLM call failed."""


# ---------------------------------------------------------------- backends

def describe_backend(config: dict) -> str:
    llm = config["llm"]
    if llm.get("backend") == "agent":
        return "agent (the executing agent writes summaries.json / topics.json)"
    if llm.get("backend") == "openai":
        cfg = llm.get("openai", {})
        return f"openai-compatible model={cfg.get('model')!r} base_url={cfg.get('base_url')!r}"
    argv = llm.get("command", {}).get("argv")
    shown = argv if isinstance(argv, str) else " ".join(map(str, argv or []))
    return f"command `{shown}` (prompt via {llm.get('command', {}).get('prompt_mode', 'stdin')})"


def preflight(config: dict) -> Optional[str]:
    """Cheap check that the configured summarizer can run, before spending time on fetch.

    Returns an error message, or None when the backend looks usable.
    """
    llm = config["llm"]
    backend = llm.get("backend", "command")
    if backend == "agent":
        return None
    if backend == "command":
        argv = llm.get("command", {}).get("argv") or []
        if isinstance(argv, str):
            try:
                argv = shlex.split(argv)
            except ValueError as exc:
                return f"invalid `command` in config.json: {exc}"
        if not argv:
            return "config.json `command` is empty"
        executable = os.path.expanduser(str(argv[0]))
        if shutil.which(executable) is None:
            return (f"AI command not found: {argv[0]!r}. Set `command` in config.json to an installed CLI "
                    f"that reads the prompt from stdin (e.g. \"claude -p\" or \"codex exec -\"), "
                    f"or set `summarizer` to \"openai\" / \"agent\".")
        return None
    if backend == "openai":
        cfg = llm.get("openai", {})
        if not cfg.get("model"):
            return "config.json `openai.model` is empty"
        key_env = cfg.get("api_key_env")
        if key_env and not os.environ.get(key_env):
            return f"environment variable {key_env} is not set (config.json openai.api_key_env)"
        return None
    return f"unknown summarizer {backend!r}"


def call_llm(prompt: str, config: dict, timeout: Optional[int] = None) -> str:
    llm = config["llm"]
    timeout = timeout or int(llm.get("timeout_seconds", 300))
    backend = llm.get("backend", "command")
    if backend == "command":
        return _call_command(prompt, llm.get("command", {}), timeout)
    if backend == "openai":
        return _call_openai(prompt, llm.get("openai", {}), timeout)
    if backend == "agent":
        raise LLMError("summarizer is 'agent': the executing agent writes summaries itself, no script-side LLM call")
    raise LLMError(f"unknown llm.backend: {backend!r} (expected 'agent', 'command' or 'openai')")


def _call_command(prompt: str, cfg: dict, timeout: int) -> str:
    argv = cfg.get("argv") or []
    if isinstance(argv, str):
        try:
            argv = shlex.split(argv)
        except ValueError as exc:
            raise LLMError(f"invalid llm.command.argv: {exc}") from exc
    argv = [str(a) for a in argv]
    if not argv:
        raise LLMError("llm.command.argv is empty")
    argv[0] = os.path.expanduser(argv[0])
    mode = cfg.get("prompt_mode", "stdin")
    env = os.environ.copy()
    env.update({str(k): str(v) for k, v in (cfg.get("env") or {}).items()})

    prompt_file: Optional[str] = None
    stdin_text: Optional[str] = None
    try:
        if mode == "stdin":
            stdin_text = prompt
        elif mode == "file":
            with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as handle:
                handle.write(prompt)
                prompt_file = handle.name
            if any("{prompt_file}" in a for a in argv):
                argv = [a.replace("{prompt_file}", prompt_file) for a in argv]
            else:
                argv.append(prompt_file)
        elif mode == "arg":
            if any("{prompt}" in a for a in argv):
                argv = [a.replace("{prompt}", prompt) for a in argv]
            else:
                argv.append(prompt)
        else:
            raise LLMError(f"unknown llm.command.prompt_mode: {mode!r}")

        try:
            result = subprocess.run(
                argv,
                input=stdin_text,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=timeout,
                env=env,
            )
        except FileNotFoundError as exc:
            raise LLMError(f"LLM command not found: {argv[0]}") from exc
        except OSError as exc:  # e.g. E2BIG "Argument list too long" in arg mode
            raise LLMError(f"cannot start LLM command ({exc}); for long prompts prefer prompt_mode='stdin' or 'file'") from exc
        except subprocess.TimeoutExpired as exc:
            raise LLMError(f"LLM command timed out after {timeout}s") from exc

        if result.returncode != 0:
            raise LLMError(f"LLM exit {result.returncode}: {(result.stderr or result.stdout)[:400]}")
        output = result.stdout
        if cfg.get("strip_first_line") and "\n" in output:
            output = output.split("\n", 1)[1]
        return output
    finally:
        if prompt_file:
            Path(prompt_file).unlink(missing_ok=True)


def _call_openai(prompt: str, cfg: dict, timeout: int) -> str:
    try:
        import requests
    except ImportError as exc:  # pragma: no cover
        raise LLMError("the openai backend needs 'requests': pip install requests") from exc

    model = cfg.get("model")
    if not model:
        raise LLMError("llm.openai.model is empty")
    headers = {"Content-Type": "application/json"}
    key_env = cfg.get("api_key_env")
    if key_env:
        key = os.environ.get(key_env)
        if not key:
            raise LLMError(f"environment variable {key_env} is not set (llm.openai.api_key_env)")
        headers["Authorization"] = f"Bearer {key}"
    headers.update({str(k): str(v) for k, v in (cfg.get("extra_headers") or {}).items()})

    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
    }
    if cfg.get("temperature") is not None:
        body["temperature"] = cfg["temperature"]
    body.update(cfg.get("extra_body") or {})

    url = str(cfg.get("base_url") or "https://api.openai.com/v1").rstrip("/") + "/chat/completions"
    host = (urlparse(url).hostname or "").lower()
    is_loopback = host in ("localhost", "127.0.0.1", "::1")
    if not is_loopback and host:
        try:
            is_loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            pass
    try:
        if is_loopback:
            with requests.Session() as session:
                session.trust_env = False  # never route local Ollama/vLLM through HTTP(S)_PROXY
                response = session.post(url, headers=headers, json=body, timeout=timeout)
        else:
            response = requests.post(url, headers=headers, json=body, timeout=timeout)
    except requests.RequestException as exc:
        raise LLMError(f"HTTP request failed: {type(exc).__name__}: {exc}") from exc
    if response.status_code >= 400:
        raise LLMError(f"HTTP {response.status_code}: {response.text[:400]}")
    try:
        payload = response.json()
        content = payload["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise LLMError(f"unexpected response shape: {response.text[:400]}") from exc
    if isinstance(content, list):  # some providers return content parts
        content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return str(content or "")


def call_json_with_retries(
    prompt: str,
    config: dict,
    validate: Callable[[dict], dict],
    label: str,
    retries: Optional[int] = None,
    timeout: Optional[int] = None,
) -> dict:
    """Call the LLM, extract a JSON object, validate it; retry with backoff on any failure."""
    retries = int(config["llm"].get("max_retries", 2)) if retries is None else retries
    last_error: Optional[Exception] = None
    for attempt in range(retries + 1):
        try:
            output = call_llm(prompt, config, timeout=timeout)
            return validate(extract_json_object(output))
        except Exception as exc:  # noqa: BLE001 - surface every failure into the retry loop
            last_error = exc
            log(f"❌ {label} attempt {attempt + 1}/{retries + 1}: {type(exc).__name__}: {str(exc)[:300]}", "llm")
            if attempt < retries:
                time.sleep(min(2 ** attempt * 2, 30))
    raise LLMError(f"{label} failed after {retries + 1} attempts: {last_error}")


# ---------------------------------------------------------------- JSON extraction

def _as_dict(value):
    if isinstance(value, dict):
        return value
    if isinstance(value, list) and value and isinstance(value[0], dict):
        return value[0]
    return None


def extract_json_object(text: str) -> dict:
    """Extract one JSON object from model output.

    Strategies: direct parse → strip ``` fences → raw_decode from first '{' →
    brace balancing → salvage unescaped ASCII quotes inside string values.
    """
    text = (text or "").strip()
    try:
        found = _as_dict(json.loads(text))
        if found is not None:
            return found
    except json.JSONDecodeError:
        pass

    fence = re.search(r"```(?:json)?\s*(.+?)\s*```", text, re.DOTALL)
    if fence:
        inner = fence.group(1).strip()
        try:
            found = _as_dict(json.loads(inner))
            if found is not None:
                return found
        except json.JSONDecodeError:
            text = inner

    first = text.find("{")
    if first != -1:
        try:
            obj, _ = json.JSONDecoder().raw_decode(text[first:])
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass

        blob = _balanced_object(text, first)
        if blob:
            try:
                obj = json.loads(blob)
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                pass

        salvaged = salvage_unescaped_quotes(blob or text[first:])
        if salvaged:
            try:
                obj, _ = json.JSONDecoder().raw_decode(salvaged)
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                pass

    raise ValueError(
        f"cannot extract JSON object (len={len(text)}): first 200={text[:200]!r} last 200={text[-200:]!r}"
    )


def _balanced_object(text: str, start: int) -> Optional[str]:
    depth = 0
    in_string = False
    escape = False
    for i in range(start, len(text)):
        ch = text[i]
        if escape:
            escape = False
            continue
        if ch == "\\":
            escape = True
            continue
        if ch == '"':
            in_string = not in_string
            continue
        if in_string:
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    return None


def salvage_unescaped_quotes(text: str) -> Optional[str]:
    """Replace bare ASCII quotes inside JSON string values with 「」.

    Tracks object/array context so strings inside arrays are treated as values.
    A quote closes a string only if the next non-space char is a structural char
    that fits the context (':' for keys; ',', '}', ']' for values).
    """
    if not text or text[0] != "{":
        return None
    out: list[str] = []
    stack: list[str] = []
    i, n = 0, len(text)
    in_string = False
    is_key = False
    open_quote = True
    while i < n:
        ch = text[i]
        if not in_string:
            if ch in "{[":
                stack.append(ch)
            elif ch in "}]":
                if stack:
                    stack.pop()
                if not stack:
                    out.append(ch)
                    return "".join(out)
            elif ch == '"':
                prev = next((c for c in reversed(out) if c not in " \n\t\r"), "")
                is_key = bool(stack) and stack[-1] == "{" and prev in ("{", ",")
                in_string = True
                open_quote = True
            out.append(ch)
            i += 1
            continue

        if ch == "\\" and i + 1 < n:
            out.append(ch)
            out.append(text[i + 1])
            i += 2
            continue
        if ch == '"':
            j = i + 1
            while j < n and text[j] in " \n\t\r":
                j += 1
            nxt = text[j] if j < n else ""
            closers = (":",) if is_key else (",", "}", "]")
            if nxt in closers or nxt == "":
                in_string = False
                out.append(ch)
            else:
                out.append("「" if open_quote else "」")
                open_quote = not open_quote
            i += 1
            continue
        if ch == "\n":
            out.append("\\n")
            i += 1
            continue
        out.append(ch)
        i += 1
    return None
