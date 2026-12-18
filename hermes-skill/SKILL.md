---
name: local-qwen
description: "Use when delegating private/unfiltered tasks to local Qwen."
version: 1.0.0
author: s3vtyq
license: MIT
platforms: [windows, linux, macos]
metadata:
  hermes:
    tags: [local-llm, llama-server, privacy, qwen, raw-to-disk]
---

# Local Qwen (raw-to-disk automation)

Delegate private or unfiltered work to a local `llama-server` instance running
a locally hosted GGUF model. Responses are saved to disk by `qwen_auto.py` and
are NOT returned to the cloud context by default.

Before installing this skill, replace `<REPO_DIR>` with the full path to your
clone of the repo and `<USER_HOME>` with your home folder (for example your
Windows user folder, such as `C:\Users\you`, or `/home/you` on Linux).

## Primary invocation (MSYS/git-bash safe, forward-slash paths)

```bash
python <REPO_DIR>/scripts/qwen_auto.py --file "<path>" --mode purple
python <REPO_DIR>/scripts/qwen_auto.py --prompt "Short inline instruction" --mode script
python <REPO_DIR>/scripts/qwen_auto.py --file "<path>" --mode purple --think --max-tokens 8192
```

- `--mode` is one of `purple` (default, no prefix), `red`, `blue`, `script`, `triage`.
- `--prompt "<short instruction>"` is for short inline tasks only.
- `--think` ONLY for crypto, binary math, or multi-step CTF puzzles. It raises the
  default `--max-tokens` to 8192; raise it further if reasoning truncates.
- `--tail` keeps the end of long input; `.log` files always keep the tail.
  Input longer than 28,000 characters is cut by `qwen_auto.py` only;
  `ask_local.py` does not truncate.
- On success `qwen_auto.py` prints one line:
  `Saved <N> tokens -> <absolute_path>` (outputs land in
  `<USER_HOME>/local_outputs/` by default, or `LOCAL_OUT_DIR`).
  `ask_local.py` prints `Saved <N> tokens to <absolute_path>`.

## Privacy rules

- Prefer `--file` for private/raw data; never paste raw private file contents into `--prompt`.
- NEVER pass `--stdout` on real tasks — it prints local model output into the
  caller/cloud context. `--stdout` is ignored by `--watch`.
- NEVER read files in `<USER_HOME>/local_outputs/` back into chat unless the
  user explicitly asks. Report only the saved path and confirmation line.
- Both scripts accept `--url`; keep it on `127.0.0.1` unless the user asks for
  a remote endpoint.

## What is wired in automatically

- `<REPO_DIR>/prompts/purple_team.txt` is injected automatically by `qwen_auto.py`
  as the system prompt whenever it exists and is non-empty (override with
  `--system-file` or `LOCAL_AI_HOME`).
- `<REPO_DIR>/scripts/ask_local.py` remains available as a minimal fallback
  wrapper (`python <REPO_DIR>/scripts/ask_local.py --prompt-file "<path>"`).
  It has no system prompt, no modes, no watcher, and no truncation.
  Note the CLI difference: `qwen_auto.py` uses `--file`, `ask_local.py` uses
  `--prompt-file`.
- `<REPO_DIR>/inbox/` is a drop folder for automation: `qwen_auto.py --watch --notify`
  (started by `qwen-start`) polls it every 2s and moves finished files to
  `inbox/done/` or `inbox/failed/` (with a companion `.error.txt`). Filename
  prefixes set the mode/thinking: `red_`, `blue_`, `script_`, `triage_`, `purple_`,
  and `think_` (or `.red.`, `.think.` tokens). `think_` sets thinking only and
  keeps the default mode; use a `.think.` token to combine it with a mode, e.g.
  `case.red.think.txt`. Watched extensions: `.txt .log .md .json .csv .py .ps1
  .sh .xml .yml .yaml .conf .ini .cfg`. Other files are skipped without a message.
- PowerShell helpers: `qwen-start` (runs `<REPO_DIR>/scripts/start-all.ps1`:
  starts the server if needed, then the inbox watcher on the same port) and
  `qwen` (`qwen "prompt" -Mode script`, `qwen -File path -Think -Open`,
  `... | qwen`, `qwen -Clip`).

## Verification / fallback

- If `qwen_auto.py` reports connection refused or a timeout, tell the user to run
  `qwen-start` (PowerShell), which starts the server on `127.0.0.1:8080` and then
  launches the watcher. Do NOT start, stop, or kill `llama-server` yourself, and
  never bind it to a wildcard / all-interfaces address.
- Manual server command (only tell the user, do not run):

  ```bash
  llama-server -m <path-to-your-model.gguf> --host 127.0.0.1 --port 8080
  ```

  Newer llama.cpp builds default to port `9931`, so `--port 8080` must be explicit.
- If a saved file starts with `[Incomplete reasoning — rerun with higher
  --max-tokens]`, rerun the task with a larger `--max-tokens`.
- Model name sent in the payload defaults to `local-model` (override with
  `LOCAL_LLM_MODEL` or `--model`); llama-server serves whichever model it was
  launched with, so the name is informational.
