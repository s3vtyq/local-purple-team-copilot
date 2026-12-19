#!/usr/bin/env python3
"""qwen_auto.py - local LLM automation runner (stdlib only).

Sends prompts, files, or stdin to a local llama-server (OpenAI-compatible
endpoint), injects the local system prompt (prompts/purple_team.txt) when
present, saves the reply to disk, and prints only a one-line confirmation.
Optionally watches an inbox folder for dropped files.

Privacy: do NOT pass --stdout for real work. --stdout prints the local model's
output into the caller / cloud context, defeating raw-to-disk privacy.
"""

from __future__ import annotations

import argparse
import errno
import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


def _default_ai_home() -> Path:
    env_home = os.environ.get("LOCAL_AI_HOME")
    if env_home:
        return Path(env_home).expanduser()
    repo_root = Path(__file__).resolve().parent.parent
    if (repo_root / "prompts").is_dir():
        return repo_root
    return Path.home() / "local-ai"


AI_HOME = _default_ai_home()
SYSTEM_FILE = AI_HOME / "prompts" / "purple_team.txt"
OUT_DIR = Path(
    os.environ.get("LOCAL_OUT_DIR", str(Path.home() / "local_outputs"))
).expanduser()
INBOX_DIR = Path(
    os.environ.get("LOCAL_INBOX_DIR", str(AI_HOME / "inbox"))
).expanduser()
DEFAULT_URL = os.environ.get(
    "LOCAL_LLM_URL", "http://127.0.0.1:8080/v1/chat/completions"
)
DEFAULT_MODEL = os.environ.get("LOCAL_LLM_MODEL", "local-model")

WATCH_EXTS = {
    ".txt", ".log", ".md", ".json", ".csv", ".py", ".ps1",
    ".sh", ".xml", ".yml", ".yaml", ".conf", ".ini", ".cfg",
}
SKIP_SUFFIXES = (".tmp", ".part", ".crdownload")

MODE_PREFIX = {
    "purple": "",
    "red": "[RED]\n",
    "blue": "[BLUE]\n",
    "script": "[SCRIPT]\n",
    "triage": "[TRIAGE]\n",
}

SERVER_HINT = (
    "Make sure llama-server is running locally, e.g.: llama-server "
    "-m <path-to-your-model.gguf> --host 127.0.0.1 --port 8080 "
    "(newer llama.cpp builds default to port 9931, so pass --port 8080 explicitly; "
    "keep the host bound to 127.0.0.1)."
)

# Concurrency control
WATCHER_LOCK_NAME = ".watcher.lock"
PROCESSING_SUFFIX = ".processing"
MAX_FILE_SIZE = 10 * 1024 * 1024  # 10MB max file size for inbox watcher
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}


def acquire_watcher_lock(inbox: Path) -> tuple[bool, int | None]:
    """Acquire singleton watcher lock. Returns (success, pid)."""
    lock_path = inbox / WATCHER_LOCK_NAME
    try:
        # Use O_CREAT | O_EXCL for atomic lock creation
        fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        try:
            os.write(fd, f"{os.getpid()}\n".encode())
        finally:
            os.close(fd)
        return True, os.getpid()
    except FileExistsError:
        # Lock exists - check if process is still alive
        try:
            pid_text = lock_path.read_text(encoding="utf-8", errors="replace").strip()
            if pid_text.isdigit():
                existing_pid = int(pid_text)
                # Check if process exists (cross-platform)
                if sys.platform == "win32":
                    import ctypes
                    kernel32 = ctypes.windll.kernel32
                    handle = kernel32.OpenProcess(1, False, existing_pid)  # SYNCHRONIZE = 0x00100000
                    if handle:
                        kernel32.CloseHandle(handle)
                        return False, existing_pid
                    # Process dead - we can take the lock
                else:
                    try:
                        os.kill(existing_pid, 0)  # Signal 0 just checks existence
                        return False, existing_pid
                    except OSError:
                        # Process dead - we can take the lock
                        pass
            # Stale lock - remove and retry
            lock_path.unlink(missing_ok=True)
            return acquire_watcher_lock(inbox)
        except OSError:
            return False, None


def release_watcher_lock(inbox: Path) -> None:
    """Release singleton watcher lock."""
    lock_path = inbox / WATCHER_LOCK_NAME
    try:
        lock_path.unlink(missing_ok=True)
    except OSError:
        pass


def acquire_file_lock(item: Path) -> bool:
    """Acquire per-file processing lock using atomic create.
    Returns True if lock acquired, False if already locked."""
    lock_path = item.with_suffix(item.suffix + PROCESSING_SUFFIX)
    try:
        fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
        return True
    except FileExistsError:
        return False
    except OSError:
        return False


def release_file_lock(item: Path) -> None:
    """Release per-file processing lock."""
    lock_path = item.with_suffix(item.suffix + PROCESSING_SUFFIX)
    try:
        lock_path.unlink(missing_ok=True)
    except OSError:
        pass


def atomic_move(src: Path, dest: Path) -> None:
    """Atomically move file, using os.replace on same filesystem.
    Falls back to copy+unlink with verification for cross-filesystem."""
    try:
        # Try atomic replace first (same filesystem)
        os.replace(str(src), str(dest))
    except OSError as e:
        if e.errno in (18, errno.EXDEV if 'errno' in globals() else 18):  # Cross-device link
            # Copy then unlink with verification
            shutil.copy2(str(src), str(dest))
            # Verify copy succeeded
            if dest.exists() and dest.stat().st_size == src.stat().st_size:
                src.unlink(missing_ok=True)
            else:
                dest.unlink(missing_ok=True)
                raise
        else:
            raise


def validate_loopback_url(url: str) -> tuple[bool, str]:
    """Validate that URL points to loopback address.
    Returns (is_loopback, warning_message)."""
    try:
        parsed = urllib.parse.urlparse(url)
        hostname = parsed.hostname or ""
        # Handle IPv6 in brackets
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


def load_system_prompt(path: Path) -> str:
    if path.is_file():
        try:
            return path.read_text(encoding="utf-8", errors="replace").strip()
        except OSError as exc:
            print(
                f"WARNING: System prompt file exists but cannot be read: {path} ({exc})",
                file=sys.stderr,
                flush=True,
            )
            return ""
    return ""


def trim_text(text: str, max_chars: int, tail: bool) -> str:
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


def unique_path(directory: Path, stem: str, ext: str) -> Path:
    candidate = directory / f"{stem}{ext}"
    counter = 1
    while candidate.exists():
        candidate = directory / f"{stem}_{counter}{ext}"
        counter += 1
    return candidate


def write_unique(directory: Path, stem: str, ext: str, text: str) -> Path:
    counter = 0
    while True:
        name = f"{stem}{ext}" if counter == 0 else f"{stem}_{counter}{ext}"
        candidate = directory / name
        try:
            with open(candidate, "x", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
            return candidate
        except FileExistsError:
            counter += 1


def sanitize_tag(tag: str) -> str:
    safe = "".join(ch if (ch.isalnum() or ch in "-_") else "_" for ch in tag)[:40]
    return safe or "local"


def sanitize_url_for_logging(url: str) -> str:
    """Strip credentials from URL for safe logging."""
    try:
        parsed = urllib.parse.urlparse(url)
        if parsed.username or parsed.password:
            # Reconstruct without credentials
            netloc = parsed.hostname or ""
            if parsed.port:
                netloc += f":{parsed.port}"
            return urllib.parse.urlunparse((
                parsed.scheme, netloc, parsed.path, parsed.params, parsed.query, parsed.fragment
            ))
        return url
    except Exception:
        return "<malformed-url>"


def call_local(
    user_text: str,
    *,
    system_text: str,
    url: str,
    model: str,
    think: bool,
    max_tokens: int,
    timeout: int,
    out_dir: Path,
    tag: str,
    stdout: bool = False,
    open_file: bool = False,
    notify: bool = False,
) -> Path:
    messages: list[dict[str, str]] = []
    if system_text:
        messages.append({"role": "system", "content": system_text})
    messages.append({"role": "user", "content": user_text})

    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": 0.6 if think else 0.7,
        "top_p": 0.95 if think else 0.8,
        "top_k": 20,
        "presence_penalty": 1.5,
        "repeat_penalty": 1.0,
        "chat_template_kwargs": {"enable_thinking": bool(think)},
        "stream": False,
    }

    # Separate connect timeout (short) and read timeout (long, based on max_tokens)
    # Estimate ~10 tokens/sec for conservative read timeout
    connect_timeout = min(10, timeout)
    read_timeout = max(timeout, max_tokens // 10 + 30)  # At least 30s buffer

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    safe_url = sanitize_url_for_logging(url)
    try:
        # urllib doesn't support separate connect/read timeouts directly.
        # Use a custom opener with timeout for connect, then rely on socket timeout for read.
        import socket
        old_timeout = socket.getdefaulttimeout()
        socket.setdefaulttimeout(connect_timeout)
        try:
            with urllib.request.urlopen(req, timeout=read_timeout) as resp:
                raw = resp.read()
        finally:
            socket.setdefaulttimeout(old_timeout)
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", errors="replace").strip()[:400]
        except Exception:
            pass
        detail = f" - {body}" if body else ""
        raise RuntimeError(
            f"HTTP {exc.code} {exc.reason} from {safe_url}{detail}. {SERVER_HINT}"
        ) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"Cannot reach {safe_url} ({exc.reason}). {SERVER_HINT}"
        ) from exc
    except (TimeoutError, ConnectionError, OSError) as exc:
        raise RuntimeError(
            f"Network error talking to {safe_url} ({exc}). {SERVER_HINT}"
        ) from exc

    try:
        data = json.loads(raw.decode("utf-8", errors="replace"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Server returned invalid JSON from {url}: {exc}") from exc

    choices = data.get("choices") if isinstance(data, dict) else None
    if not isinstance(choices, list) or not choices:
        raise RuntimeError(f"Server response has no choices from {url}.")
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    if not isinstance(message, dict):
        message = {}

    raw_content = message.get("content")
    raw_reasoning = message.get("reasoning_content")
    content = raw_content.strip() if isinstance(raw_content, str) else ""
    reasoning = raw_reasoning.strip() if isinstance(raw_reasoning, str) else ""

    if think and reasoning and not content:
        final_text = (
            "[Incomplete reasoning — rerun with higher --max-tokens]\n\n" + reasoning
        )
    elif think and reasoning and content:
        final_text = f"# Reasoning\n\n{reasoning}\n\n# Answer\n\n{content}"
    else:
        final_text = content or "(empty response)"
    if not final_text.endswith("\n"):
        final_text += "\n"

    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = write_unique(
        out_dir, f"{sanitize_tag(tag)}_{int(time.time() * 1000)}", ".md", final_text
    )

    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    toks = usage.get("completion_tokens")
    if not isinstance(toks, int):
        toks = len((content + " " + reasoning).split())
    print(f"Saved {toks} tokens -> {out_path.resolve()}", flush=True)

    if notify:
        print("\a", end="", flush=True)
    if open_file and hasattr(os, "startfile"):
        try:
            os.startfile(str(out_path))
        except OSError as exc:
            print(f"Warning: could not open {out_path}: {exc}", file=sys.stderr)
    if stdout:
        print("\n" + final_text, flush=True)

    return out_path


def mode_from_filename(name: str, default_mode: str) -> tuple[str, bool]:
    low = name.lower()
    think = low.startswith("think_") or ".think." in low
    for key in ("red", "blue", "script", "triage", "purple"):
        if low.startswith(f"{key}_") or f".{key}." in low:
            return key, think
    return default_mode, think


def file_is_ready(path: Path) -> bool:
    try:
        size1 = path.stat().st_size
        if size1 == 0:
            return False
        time.sleep(0.6)
        return path.exists() and path.stat().st_size == size1
    except OSError:
        return False


def watch_inbox(args: argparse.Namespace, system_text: str) -> None:
    inbox = Path(args.inbox)
    done_dir = inbox / "done"
    failed_dir = inbox / "failed"
    for d in (inbox, done_dir, failed_dir):
        d.mkdir(parents=True, exist_ok=True)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Acquire singleton watcher lock
    lock_acquired, existing_pid = acquire_watcher_lock(inbox)
    if not lock_acquired:
        print(
            f"ERROR: Another watcher is already running (PID {existing_pid}). "
            f"If this is a stale lock, remove {inbox / WATCHER_LOCK_NAME} and retry.",
            file=sys.stderr,
            flush=True,
        )
        return

    print(
        f"Watching {inbox} every 2s (Ctrl+C to stop). "
        "Prefix filenames with red_, blue_, script_, triage_, purple_, or think_.",
        flush=True,
    )
    try:
        while True:
            try:
                entries = sorted(inbox.iterdir())
            except OSError as exc:
                print(f"Watcher: cannot read {inbox}: {exc}", file=sys.stderr, flush=True)
                entries = []
            for item in entries:
                try:
                    if not item.is_file() or item.name.startswith("."):
                        continue
                    if item.name == WATCHER_LOCK_NAME:
                        continue
                    low = item.name.lower()
                    if low.endswith(SKIP_SUFFIXES):
                        continue
                    if item.suffix.lower() not in WATCH_EXTS:
                        continue
                    # Check file size before reading (DoS prevention)
                    try:
                        fsize = item.stat().st_size
                        if fsize > MAX_FILE_SIZE:
                            print(
                                f"SKIPPED {item.name}: file size {fsize:,} bytes "
                                f"exceeds limit {MAX_FILE_SIZE:,} bytes",
                                file=sys.stderr,
                                flush=True,
                            )
                            # Move to failed with error
                            dest = write_unique(
                                failed_dir, f"{item.stem}_{int(time.time() * 1000)}", item.suffix
                            )
                            shutil.move(str(item), str(dest))
                            dest.with_name(dest.name + ".error.txt").write_text(
                                f"FileTooLarge: {fsize} bytes exceeds {MAX_FILE_SIZE} limit\n",
                                encoding="utf-8",
                            )
                            continue
                    except OSError:
                        continue
                    if not file_is_ready(item):
                        continue
                except OSError:
                    continue

                # Acquire per-file processing lock
                if not acquire_file_lock(item):
                    # Another process is handling this file
                    continue

                mode, auto_think = mode_from_filename(item.name, args.mode)
                think = args.think or auto_think
                max_tokens = (
                    args.max_tokens
                    if args.max_tokens is not None
                    else (8192 if think else 2048)
                )
                try:
                    raw = item.read_text(encoding="utf-8", errors="replace")
                    body = trim_text(
                        raw,
                        args.max_chars,
                        tail=args.tail or item.suffix.lower() == ".log",
                    )
                    prompt = f"{MODE_PREFIX[mode]}Analyze file: {item.name}\n\n{body}"
                    call_local(
                        prompt,
                        system_text=system_text,
                        url=args.url,
                        model=args.model,
                        think=think,
                        max_tokens=max_tokens,
                        timeout=args.timeout,
                        out_dir=out_dir,
                        tag=item.stem,
                        stdout=False,
                        open_file=args.open,
                        notify=args.notify,
                    )
                    # Use write_unique for atomic, collision-resistant destination
                    dest = write_unique(
                        done_dir, f"{item.stem}_{int(time.time() * 1000)}", item.suffix
                    )
                    atomic_move(item, dest)
                except Exception as exc:
                    print(f"FAILED {item.name}: {exc}", file=sys.stderr, flush=True)
                    try:
                        dest = write_unique(
                            failed_dir, f"{item.stem}_{int(time.time() * 1000)}", item.suffix
                        )
                        atomic_move(item, dest)
                        dest.with_name(dest.name + ".error.txt").write_text(
                            f"{type(exc).__name__}: {exc}\n", encoding="utf-8"
                        )
                    except OSError as move_exc:
                        print(
                            f"Watcher: could not move {item.name} to failed: {move_exc}",
                            file=sys.stderr,
                            flush=True,
                        )
                finally:
                    release_file_lock(item)
            time.sleep(2.0)
    except KeyboardInterrupt:
        print("\nWatcher stopped.", flush=True)
    finally:
        release_watcher_lock(inbox)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="qwen_auto.py",
        description=(
            "Automated local LLM runner and inbox watcher (stdlib only). "
            "Output goes to disk; only a one-line confirmation is printed "
            "unless --stdout is passed."
        ),
        epilog=(
            "Privacy: leave --stdout OFF for real tasks. Passing --stdout prints "
            "the local model's output into the caller/cloud context."
        ),
    )
    parser.add_argument("--prompt", help="Short inline instruction.")
    parser.add_argument("--file", help="Path to a local input file (preferred for private/raw data).")
    parser.add_argument("--stdin", action="store_true", help="Read additional input from stdin (UTF-8).")
    parser.add_argument(
        "--mode",
        choices=tuple(MODE_PREFIX),
        default="purple",
        help="Task mode prefix added to the prompt (default: purple).",
    )
    parser.add_argument(
        "--think",
        action="store_true",
        help="Enable thinking mode (default --max-tokens becomes 8192).",
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=None,
        help="Max tokens to generate (default: 8192 with --think, else 2048).",
    )
    parser.add_argument(
        "--max-chars",
        type=int,
        default=28000,
        help="Truncation limit in characters (default: 28000; 0 or less disables truncation).",
    )
    parser.add_argument(
        "--tail",
        action="store_true",
        help="When truncating, keep the tail instead of the head (.log files always keep tail).",
    )
    parser.add_argument("--system-file", default=str(SYSTEM_FILE), help="System prompt file (default: <LOCAL_AI_HOME>/prompts/purple_team.txt).")
    parser.add_argument("--out-dir", default=str(OUT_DIR), help="Output directory (default: LOCAL_OUT_DIR or <user home>/local_outputs).")
    parser.add_argument("--inbox", default=str(INBOX_DIR), help="Inbox directory for --watch (default: LOCAL_INBOX_DIR or <LOCAL_AI_HOME>/inbox).")
    parser.add_argument("--url", default=DEFAULT_URL, help="Chat completions URL (default: LOCAL_LLM_URL env or http://127.0.0.1:8080/v1/chat/completions).")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Model name in payload (default: LOCAL_LLM_MODEL env or local-model).")
    parser.add_argument("--timeout", type=int, default=300, help="HTTP timeout seconds (default: 300).")
    parser.add_argument("--open", action="store_true", help="Open the saved Markdown file (os.startfile on Windows).")
    parser.add_argument("--notify", action="store_true", help="Ring the terminal bell when done.")
    parser.add_argument(
        "--stdout",
        action="store_true",
        help="Also print the model output to stdout. WARNING: this exposes local output to the caller/cloud context. Leave OFF for private work. Ignored with --watch (the watcher never prints model output).",
    )
    parser.add_argument("--watch", action="store_true", help="Watch the inbox folder and process dropped files automatically.")
    return parser


def main(argv=None) -> int:
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    parser = build_parser()
    args = parser.parse_args(argv)

    # Validate --url for loopback binding (privacy boundary)
    is_loopback, url_warning = validate_loopback_url(args.url)
    if not is_loopback:
        print(url_warning, file=sys.stderr, flush=True)

    # Validate --system-file exists and warn if not found (but don't error)
    system_file_path = Path(args.system_file)
    if not system_file_path.is_file():
        print(
            f"WARNING: System prompt file not found: {system_file_path}. "
            "Proceeding without system prompt.",
            file=sys.stderr,
            flush=True,
        )

    system_text = load_system_prompt(system_file_path)

    if args.watch:
        watch_inbox(args, system_text)
        return 0

    parts: list[str] = []
    if args.prompt and args.prompt.strip():
        parts.append(args.prompt.strip())

    tag = "local"
    if args.file:
        src = Path(args.file).expanduser()
        # Path traversal protection: resolve and verify within allowed roots
        allowed_roots = [Path.cwd(), AI_HOME]
        try:
            src = resolve_safe_path(src, allowed_roots)
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2
        if not src.is_file():
            print(f"Error: file not found: {src}", file=sys.stderr)
            return 2
        tag = src.stem
        try:
            content = src.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            print(f"Error: cannot read {src}: {exc}", file=sys.stderr)
            return 2
        parts.append(
            trim_text(content, args.max_chars, tail=args.tail or src.suffix.lower() == ".log")
        )

    if args.stdin:
        try:
            piped = sys.stdin.buffer.read().decode("utf-8", errors="replace").strip()
        except Exception:
            piped = sys.stdin.read().strip()
        if piped:
            parts.append(trim_text(piped, args.max_chars, tail=args.tail))

    if not parts:
        parser.error("no input: provide --prompt, --file, --stdin, or --watch")

    prefix = MODE_PREFIX[args.mode]
    user_text = prefix + "\n\n---\n\n".join(parts)
    max_tokens = (
        args.max_tokens if args.max_tokens is not None else (8192 if args.think else 2048)
    )

    try:
        call_local(
            user_text,
            system_text=system_text,
            url=args.url,
            model=args.model,
            think=args.think,
            max_tokens=max_tokens,
            timeout=args.timeout,
            out_dir=Path(args.out_dir),
            tag=tag,
            stdout=args.stdout,
            open_file=args.open,
            notify=args.notify,
        )
    except RuntimeError as exc:
        print(f"qwen_auto.py: error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
