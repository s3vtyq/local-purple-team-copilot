# Local Purple Team Copilot

A small set of scripts I use for lab and CTF practice. They let a cloud
assistant (or me) send a task to a model running on my own computer through
`llama-server`. The answer is written to a Markdown file on disk. The terminal
prints only one line saying where it was saved, so the answer does not go back
into the cloud chat unless I ask for it.

It is meant for reading big log files, checking configs and scripts, and
drafting detection notes without pasting raw data into a cloud chat.

## How it works

```text
+------------------------------+            +------------------------------------------+
| Cloud planner / assistant    |            | Local machine (trust boundary)           |
| (cloud chat context)         |  path +    |                                          |
|                              |  short     |  scripts/qwen_auto.py                    |
|  plans task, points at file  |  prompt    |      |  POST /v1/chat/completions        |
|  sees confirmation line only |----------->|      v                                   |
|  unless --stdout / file read |            |  llama-server @ 127.0.0.1:8080           |
|                              |  "Saved N  |      |  (local GGUF model)               |
|                              |  tokens -> |      v                                   |
|                              |  <path>"   |  ~/local_outputs/*.md                    |
+------------------------------+<-----------|                                          |
                                            |  prompts/purple_team.txt -> system msg   |
                                            |  inbox/ -> done/ or failed/ + .error.txt |
                                            +------------------------------------------+
```

By default all traffic goes to `127.0.0.1:8080` only. Both Python scripts accept
`--url`, so you can point them at another server, but then the data is no
longer local.

## Files

```text
.
├── README.md
├── LICENSE
├── .gitignore
├── scripts/
│   ├── qwen_auto.py                  # main script: one-shot runs + inbox watcher
│   ├── ask_local.py                  # smaller fallback, no system prompt or watcher
│   ├── start-all.ps1                 # starts llama-server if needed, then watches inbox
│   └── powershell_profile_snippet.ps1
├── prompts/
│   └── purple_team.txt               # system prompt used by qwen_auto.py
├── hermes-skill/
│   └── SKILL.md                      # Hermes Agent skill file
├── examples/
│   ├── sample_fake.log               # fake log with RFC 5737 test IPs only
│   └── expected_workflow.md
└── tests/
    └── test_qwen_auto.py             # unittest tests for helpers
```

## The two Python scripts

Both use the same request settings: temperature 0.6 with `--think` else 0.7,
top_p 0.95/0.8, top_k 20, presence_penalty 1.5, repeat_penalty 1.0,
`enable_thinking` set by `--think`, and `stream: false`. Both write UTF-8
Markdown to disk and print one line unless `--stdout` is passed.

| | `scripts/qwen_auto.py` | `scripts/ask_local.py` |
| --- | --- | --- |
| Input flag | `--file <path>` | `--prompt-file <path>` |
| Inline prompt | `--prompt "..."` | `--prompt "..."` |
| Stdin | `--stdin` | not supported |
| System prompt | `prompts/purple_team.txt` if present | none |
| Modes | `--mode purple\|red\|blue\|script\|triage` | none |
| Inbox watcher | `--watch` | none |
| Truncates input | yes, 28000 chars by default | no, sends the whole file |
| Default output folder | `~/local_outputs` | `~/local_outputs` |
| Confirmation line | `Saved <N> tokens -> <path>` | `Saved <N> tokens to <path>` |

Both read input files as UTF-8 and replace bad bytes instead of crashing.

Extra flags on `qwen_auto.py`: `--think` (default off), `--max-tokens` (2048,
or 8192 with `--think`), `--max-chars` (28000, `0` or less turns truncation
off), `--tail`, `--system-file`, `--out-dir`, `--inbox`, `--url`, `--model`,
`--timeout` (300s), `--open`, `--notify`, `--stdout`, `--watch`.

Extra flags on `ask_local.py`: `--think`, `--out-dir`, `--max-tokens` (2048),
`--timeout`, `--url`, `--model`, `--stdout`.

Environment variables: `LOCAL_AI_HOME` (folder holding `prompts/`; defaults to
the repo root if it has a `prompts/` folder), `LOCAL_OUT_DIR`,
`LOCAL_INBOX_DIR`, `LOCAL_LLM_MODEL` (default `local-model`), `LOCAL_LLM_URL`
(default `http://127.0.0.1:8080/v1/chat/completions`).

## Privacy boundary

| Data / action | Stays local | Reaches cloud chat |
| --- | --- | --- |
| File contents passed with `qwen_auto.py --file` or `ask_local.py --prompt-file` | yes, sent only to the configured server (loopback by default) | no |
| Saved answer in `~/local_outputs/*.md` | yes, written to disk | only if you pass `--stdout` or open and paste the file |
| Inline text in `--prompt "..."` or `--stdin` | no | yes, it is in the command/chat that calls the script |
| File paths, names, token counts | no | yes, they appear in commands and the confirmation line |
| `prompts/purple_team.txt` | yes, read by `qwen_auto.py` | only if you paste it into a cloud prompt |

Notes for beginners:

- `--prompt` and `--stdin` text can also show up in your local shell history.
- `127.0.0.1` is only reachable from your own computer, but any program on
  your computer can reach it. Do not expose the server on another interface.
- Keep `--stdout` off for real work. Both scripts warn about this in `--help`.

## Behaviour and design choices

- **Standard library only.** No `pip install` is needed.
- **Truncation is only in `qwen_auto.py`.** Input longer than 28,000 characters
  is cut. `.log` files and `--tail` keep the last 28,000 characters; other files
  keep the first 28,000. A `[Truncated: ...]` note is added, so the final prompt
  is a bit longer than the limit. 28,000 characters is a rough size guard, not
  an exact token count. `ask_local.py` does not truncate.
- **Inbox watcher.** Polls every 2 seconds. Skips dotfiles, `.tmp`/`.part`/
  `.crdownload`, zero-byte files, and extensions not in the list (`.txt .log
  .md .json .csv .py .ps1 .sh .xml .yml .yaml .conf .ini .cfg`). Before
  processing it waits 0.6s and checks the file size did not change. A writer
  that pauses for more than 0.6s can still be read too early.
- **Filename prefixes in the inbox.** `red_`, `blue_`, `script_`, `triage_`,
  `purple_` at the start (or `.red.` style with a dot before the name) set the
  mode. `think_` at the start or `.think.` sets thinking mode. `think_` on its
  own does not change the mode. Example: `think_math.txt` uses the default mode
  with thinking on; `red_think_case.txt` is mode `red` with thinking **off**
  (use `case.red.think.txt` for red + thinking); `red.think.txt` sets thinking
  only and keeps the default mode because there is no dot before `red`.
- **Done and failed folders.** The watcher moves processed files to
  `inbox/done/<name>_<unix_seconds><ext>`. On any error the file goes to
  `inbox/failed/...` with a `<moved name>.error.txt` file next to it. Skipped
  files are not logged, so a file with an unknown extension just stays in
  `inbox/`.
- **Unique output names.** Output files are `<tag>_<unix_ms>.md` where `tag` is
  the input file stem or `local` for prompt/stdin. If the name exists, `_1`,
  `_2`, ... is added.
- **`--stdout` is off by default** and is ignored in `--watch` mode.
- **Port 8080.** Newer `llama.cpp` builds default to port 9931, so
  `start-all.ps1` passes `--port 8080` to the server and passes the matching
  `--url` to the watcher. If you use `-Port 9090`, both follow it.
- **Thinking mode.** `--think` turns on `enable_thinking` and changes the
  default token limit to 8192. If the server returns reasoning with no answer
  (for example it hit the token limit), the saved file starts with
  `[Incomplete reasoning — rerun with higher --max-tokens]` instead of being
  blank. With both parts, the file has `# Reasoning` and `# Answer` sections.
- **Prompt cache.** `llama-server` keeps its own prompt cache. The scripts send
  the system message first as a normal message and do not send a `cache_prompt`
  field.

## Hardware and model notes

I tested this with a 4B Q6_K GGUF model on an RTX 4050 Laptop GPU using a
Vulkan build of `llama-server`. Nothing in the scripts is tied to that model:
any GGUF model served by an OpenAI-compatible `llama-server` should work. The
model name sent in the request defaults to `local-model` and is only
informational, because `llama-server` uses whichever model it was started with.

`start-all.ps1` uses these server flags: `-ngl 99 --parallel 1 -c <ContextSize>
-fa on -ctk q8_0 -ctv q8_0`. They need a recent `llama.cpp` build. If the
server rejects a flag, update `llama.cpp` or edit the flags in the script.

## Requirements

- Python 3. I tested with Python 3.14.9 on Windows 11.
- PowerShell for `start-all.ps1` and the profile snippet.
- `llama-server` and a GGUF model file (not included).
- No third-party Python packages.

## Quickstart

Run these from the repo root. No binaries or model weights are included.

1. Install `llama.cpp` (WinGet or a release from the llama.cpp project):

   ```powershell
   winget install ggml.llamacpp
   ```

   Check the package name with `winget search llama.cpp` if it is not found.
   Make sure `llama-server` is on `PATH`, or set `LLAMA_SERVER_EXE` to the full
   path of `llama-server.exe`.

2. Point at your model file:

   ```powershell
   $env:LOCAL_MODEL_PATH = "$HOME\models\your-model.gguf"
   ```

3. Start the server (if it is not already running) and the inbox watcher:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\start-all.ps1
   ```

   Options: `-ContextSize 8192` for less VRAM, `-Port 9090` to use another port,
   `-ModelPath` and `-ServerExe` instead of the env vars, `-Device` for a GPU
   id, `-OpenOutputs` to open saved files. The script checks
   `http://127.0.0.1:<Port>/v1/models` first and only starts the server if it
   is not answering. It then runs `python scripts/qwen_auto.py --watch --notify`
   with the matching `--url`. `python` must be on `PATH`. Ctrl+C stops the
   watcher but leaves `llama-server` running; close it yourself when done.

4. Optional PowerShell helpers: copy the whole
   `scripts/powershell_profile_snippet.ps1` into `$PROFILE` (open it with
   `notepad $PROFILE`) and edit the `$LocalQwenRepo` line to your repo path.
   If profiles are blocked, run
   `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once yourself. You get
   `qwen-start` and `qwen` (`qwen "prompt" -Mode script`,
   `qwen -File path -Think -Open`, pipeline input, `qwen -Clip`).

5. Optional Hermes skill: copy `hermes-skill/SKILL.md` to
   `~/.hermes/skills/local-qwen/SKILL.md` (or under your Hermes home if it is
   set elsewhere). In the copied file, replace `<REPO_DIR>` with the full path
   to this repo and `<USER_HOME>` with your home folder. The same two
   placeholders are used in the examples below: `<REPO_DIR>` means your clone
   path, `<USER_HOME>` means your home folder.

6. Run a task:

   ```bash
   python scripts/qwen_auto.py --file examples/sample_fake.log --mode triage
   python scripts/qwen_auto.py --prompt "Short task" --mode script
   python scripts/ask_local.py --prompt-file examples/sample_fake.log
   ```

   Output goes to `~/local_outputs/` unless `LOCAL_OUT_DIR` or `--out-dir` is
   set. The only line printed is the "Saved ..." confirmation.

## Tests and checks

Unit tests (standard library `unittest`, no server needed):

```bash
python -m unittest discover -s tests -v
```

Syntax check:

```bash
python -m py_compile scripts/qwen_auto.py scripts/ask_local.py
python scripts/qwen_auto.py --help
python scripts/ask_local.py --help
```

PowerShell parse check (parses the file, does not run it):

```powershell
$errors = $null
[System.Management.Automation.Language.Parser]::ParseFile(
  "$PWD\scripts\start-all.ps1", [ref]$null, [ref]$errors)
$errors.Count   # expect 0
```

Smoke test with a running server and no `--stdout`:

```bash
python scripts/qwen_auto.py --file examples/sample_fake.log --mode triage
```

Expected output is one `Saved <N> tokens -> <USER_HOME>/local_outputs/sample_fake_<unix_ms>.md`
line. Saved files are git-ignored.

## Limitations and responsible use

- Use only on labs, CTFs, and systems you own or have permission to test.
- Small models can make up flags, CVE IDs, offsets, and tool output. Output may
  contain `[VERIFY]` markers from the system prompt. Check anything before you
  trust it. Run `py_compile` on generated scripts and test in an isolated VM.
- The wrapper only reduces accidental copying. It cannot stop you from pasting
  private data into the cloud chat yourself or turning on `--stdout`.
- `ask_local.py` has no truncation, no system prompt, and no watcher.
- If `llama-server` is not running, the scripts exit with an error that tells
  you to start it on `127.0.0.1:8080` (newer builds default to 9931).
- No warranty; see `LICENSE`.
