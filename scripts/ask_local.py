#!/usr/bin/env python3
"""ask_local.py - minimal fallback: send a prompt to a local llama-server and save the reply to disk.

Uses only the Python standard library. By default the model output is written
to a Markdown file in --out-dir and ONLY a one-line confirmation is printed,
so local/private output never enters the caller's (cloud) context.

Pass --stdout to also print the model output to the terminal - that exposes
local output to the caller/cloud context, so avoid it for private work.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_URL = os.environ.get(
    "LOCAL_LLM_URL", "http://127.0.0.1:8080/v1/chat/completions"
)
DEFAULT_MODEL = os.environ.get("LOCAL_LLM_MODEL", "local-model")
DEFAULT_OUT_DIR = os.environ.get(
    "LOCAL_OUT_DIR", str(Path.home() / "local_outputs")
)
SERVER_HINT = (
    "Make sure llama-server is running locally, e.g.: "
    "llama-server -m <path-to-your-model.gguf> "
    "--host 127.0.0.1 --port 8080 "
    "(newer llama.cpp builds default to port 9931, so pass --port 8080 explicitly; "
    "keep the host on 127.0.0.1)."
)

# Security constants
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}
MAX_PROMPT_CHARS = 28000  # Match qwen_auto.py default


def sanitize_url_for_logging(url: str) -> str:
    """Strip credentials from URL for safe logging."""
    try:
        parsed = urllib.parse.urlparse(url)
        if parsed.username or parsed.password:
            netloc = parsed.hostname or ""
            if parsed.port:
                netloc += f":{parsed.port}"
            return urllib.parse.urlunparse((
                parsed.scheme, netloc, parsed.path, parsed.params, parsed.query, parsed.fragment
            ))
        return url
    except Exception:
        return "<malformed-url>"


def validate_loopback_url(url: str) -> tuple[bool, str]:
    """Validate that URL points to loopback address.
    Returns (is_loopback, warning_message)."""
    try:
        parsed = urllib.parse.urlparse(url)
        hostname = parsed.hostname or ""
        if hostname.startswith("[") and hostname.endswith("]"):
            hostname = hostname[1:-1]
        if hostname.lower() in LOOPBACK_HOSTS:
            return True, ""
        return False, (
            f"WARNING: --url points to non-loopback address '{hostname}'. "
            "This may expose your data to the network. "
            "Use 127.0.0.1 or localhost for local-only operation."
        )
    except Exception:
        return False, f"WARNING: Could not parse URL '{url}' for loopback validation."


def resolve_safe_path(path: Path, allowed_roots: list[Path]) -> Path:
    """Resolve path and verify it's within allowed roots.
    Raises ValueError if path escapes allowed roots."""
    resolved = path.expanduser().resolve()
    for root in allowed_roots:
        try:
            root_resolved = root.expanduser().resolve()
            resolved.relative_to(root_resolved)
            return resolved
        except ValueError:
            continue
    raise ValueError(
        f"Path '{path}' is not within allowed directories: "
        f"{', '.join(str(r) for r in allowed_roots)}"
    )


def trim_text(text: str, max_chars: int, tail: bool) -> str:
    """Truncate text to max_chars with truncation note."""
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    if tail:
        return (
            f"[Truncated: showing last {max_chars:,} of {len(text):,} chars]\n\n"
            + text[-max_chars:]
        )
    return (
        text[:max_chars]
        + f"\n\n[Truncated: showing first {max_chars:,} of {len(text):,} chars]"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ask_local.py",
        description=(
            "Send a prompt to a local llama-server (OpenAI-compatible chat "
            "completions) and write the response to a Markdown file. Only a "
            "one-line confirmation is printed unless --stdout is passed."
        ),
        epilog=(
            "Privacy note: leaving --stdout OFF keeps the local model's output "
            "on disk only. Passing --stdout prints the output into the caller / "
            "cloud context."
        ),
    )
    parser.add_argument(
        "--prompt",
        default=None,
        help="Short prompt string. Do not use for sensitive or multi-line input; use --prompt-file instead.",
    )
    parser.add_argument(
        "--prompt-file",
        default=None,
        help="UTF-8 path to a local file whose contents are sent as the prompt (keeps sensitive data off the CLI and out of cloud context). Takes precedence over --prompt.",
    )
    parser.add_argument(
        "--out-dir",
        default=DEFAULT_OUT_DIR,
        help="Directory to save responses in (default: LOCAL_OUT_DIR or <user home>/local_outputs). Created if missing.",
    )
    parser.add_argument(
        "--think",
        action="store_true",
        default=False,
        help="Enable thinking mode (default: off). Uses temperature 0.6 / top_p 0.95.",
    )
    parser.add_argument(
        "--stdout",
        action="store_true",
        default=False,
        help="Also print the model output to stdout. WARNING: this prints local output into the caller/cloud context. Leave off for private work.",
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=2048,
        help="Maximum tokens to generate (default: 2048).",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=300,
        help="HTTP timeout in seconds (default: 300).",
    )
    parser.add_argument(
        "--url",
        default=DEFAULT_URL,
        help="Chat completions endpoint (default: LOCAL_LLM_URL env var or http://127.0.0.1:8080/v1/chat/completions).",
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help="Model name sent in the request payload (default: LOCAL_LLM_MODEL env var or local-model).",
    )
    parser.add_argument(
        "--max-chars",
        type=int,
        default=MAX_PROMPT_CHARS,
        help="Truncation limit in characters for --prompt-file (default: 28000; 0 or less disables truncation).",
    )
    parser.add_argument(
        "--tail",
        action="store_true",
        help="When truncating, keep the tail instead of the head.",
    )
    return parser


def fail(message: str, code: int = 1) -> "NoReturn":  # type: ignore[name-defined]
    print(f"ask_local.py: error: {message}", file=sys.stderr)
    raise SystemExit(code)


def read_prompt(args: argparse.Namespace) -> str:
    if args.prompt_file is not None:
        path = Path(args.prompt_file).expanduser()
        # Path traversal protection
        allowed_roots = [Path.cwd()]
        try:
            path = resolve_safe_path(path, allowed_roots)
        except ValueError as exc:
            fail(str(exc), 2)
        if not path.is_file():
            fail(f"prompt file not found: {path}", 2)
        try:
            content = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            fail(f"cannot read prompt file {path}: {exc}", 2)
        # Apply truncation for large files
        return trim_text(content, args.max_chars, tail=args.tail)
    if args.prompt is None or args.prompt == "":
        fail("no input provided: pass --prompt or --prompt-file", 2)
    return args.prompt


def as_text(value) -> str:
    if value is None:
        return ""
    return value if isinstance(value, str) else str(value)


def build_markdown(content: str, reasoning: str, think: bool) -> str:
    if think and reasoning.strip() and not content.strip():
        text = (
            "[Incomplete reasoning — rerun with higher --max-tokens]\n\n" + reasoning
        )
    else:
        chunks = []
        if think and reasoning.strip():
            chunks.append("# Reasoning\n\n" + reasoning.strip())
        if content.strip():
            chunks.append(content)
        if not chunks:
            chunks.append("(empty response)")
        text = "\n\n".join(chunks)
    if not text.endswith("\n"):
        text += "\n"
    return text


def save_output(out_dir_arg: str, text: str) -> Path:
    out_dir = Path(out_dir_arg).expanduser()
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        fail(f"cannot create output directory {out_dir}: {exc}", 1)

    stamp = int(time.time() * 1000)
    counter = 0
    while True:
        name = f"local_{stamp}.md" if counter == 0 else f"local_{stamp}_{counter}.md"
        candidate = out_dir / name
        try:
            with open(candidate, "x", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
            return candidate.resolve()
        except FileExistsError:
            counter += 1
        except OSError as exc:
            fail(f"cannot write output file {candidate}: {exc}", 1)


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    args = build_parser().parse_args(argv)

    # Validate --url for loopback binding
    is_loopback, url_warning = validate_loopback_url(args.url)
    if not is_loopback:
        print(url_warning, file=sys.stderr, flush=True)

    prompt = read_prompt(args)

    payload = {
        "model": args.model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": args.max_tokens,
        "temperature": 0.6 if args.think else 0.7,
        "top_p": 0.95 if args.think else 0.8,
        "top_k": 20,
        "presence_penalty": 1.5,
        "repeat_penalty": 1.0,
        "chat_template_kwargs": {"enable_thinking": bool(args.think)},
        "stream": False,
    }

    # Separate connect timeout (short) and read timeout (long, based on max_tokens)
    connect_timeout = min(10, args.timeout)
    read_timeout = max(args.timeout, args.max_tokens // 10 + 30)

    request = urllib.request.Request(
        args.url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )

    safe_url = sanitize_url_for_logging(args.url)
    try:
        old_timeout = socket.getdefaulttimeout()
        socket.setdefaulttimeout(connect_timeout)
        try:
            with urllib.request.urlopen(request, timeout=read_timeout) as response:
                raw = response.read()
        finally:
            socket.setdefaulttimeout(old_timeout)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace").strip()
        except Exception:
            pass
        if len(detail) > 600:
            detail = detail[:600] + "..."
        suffix = f" - {detail}" if detail else ""
        fail(
            f"server returned HTTP {exc.code} {exc.reason} from {safe_url}{suffix}. {SERVER_HINT}",
            1,
        )
    except urllib.error.URLError as exc:
        fail(
            f"cannot reach llama-server at {safe_url} ({exc.reason}). {SERVER_HINT}",
            1,
        )
    except (TimeoutError, ConnectionError, OSError) as exc:
        fail(
            f"network error talking to llama-server at {safe_url} ({exc}). {SERVER_HINT}",
            1,
        )

    try:
        data = json.loads(raw.decode("utf-8", errors="replace"))
    except json.JSONDecodeError as exc:
        fail(f"server returned invalid JSON from {args.url}: {exc}", 1)

    choices = data.get("choices") or []
    if not choices or not isinstance(choices, list):
        fail(f"server response has no choices: {str(data)[:300]}", 1)

    first = choices[0] if isinstance(choices[0], dict) else {}
    message = first.get("message") or {}
    if not isinstance(message, dict):
        message = {}
    content = as_text(message.get("content"))
    reasoning = as_text(message.get("reasoning_content"))

    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    completion_tokens = usage.get("completion_tokens")
    if not isinstance(completion_tokens, int):
        completion_tokens = len((content + " " + reasoning).split())

    text = build_markdown(content, reasoning, args.think)
    saved_path = save_output(args.out_dir, text)

    print(f"Saved {completion_tokens} tokens to {saved_path}")
    if args.stdout:
        print(text, end="" if text.endswith("\n") else "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
