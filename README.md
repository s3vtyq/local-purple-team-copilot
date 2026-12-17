# Local Purple Team Copilot

A local-first automation pack that lets a cloud-based planner delegate private
or "raw" analysis tasks to a model running on your own machine through
`llama-server`. The wrapper writes model output to disk and returns only a
one-line confirmation, keeping sensitive packet/log dumps, lab notes, and
unfiltered model replies out of the cloud context unless you explicitly opt in.

Built for authorized lab, CTF, and defensive-testing workflows: triage of raw
logs, script/config review, detection engineering, and purple-team analysis.

## Architecture

```text
+------------------------------+            +------------------------------------------+
| Cloud planner / agent        |            | Local machine (trust boundary)           |
| (cloud LLM context)          |  path +    |                                          |
|                              |  short     |  scripts/qwen_auto.py                    |
|  plans task, writes file,    |  prompt    |      |  POST /v1/chat/completions        |
|  sees confirmation line only |----------->|      v                                   |
|  unless --stdout / file read |            |  llama-server @ 127.0.0.1:8080           |
|                              |  "Saved N  |      |  (local GGUF model)               |
|                              |  tokens -> |      v                                   |
|                              |  <path>"   |  <USER_HOME>/local_outputs/*.md          |
+------------------------------+<-----------|                                          |
                                            |  prompts/purple_team.txt -> system msg   |
                                            |  inbox/ -> done/ or failed/ + .error.txt |
                                            +------------------------------------------+
```

- Everything network-facing stays on loopback: `127.0.0.1:8080` (never a public
  or all-interfaces bind).
- The cloud planner sends the input **path** and a short instruction; raw file
  contents are read by the local script and posted only to the loopback server.
- `inbox/` drops let you run hands-off batch triage with the same guarantee.

## Repository layout

```text
.
├── README.md
├── LICENSE
├── .gitignore
├── scripts/
│   ├── qwen_auto.py                  # primary runner + inbox watcher (stdlib only)
│   ├── ask_local.py                  # minimal zero-system-prompt fallback
│   ├── start-all.ps1                 # starts llama-server if needed, then watcher
│   └── powershell_profile_snippet.ps1
├── prompts/
│   └── purple_team.txt               # system prompt auto-injected by qwen_auto.py
├── hermes-skill/
│   └── SKILL.md                      # Hermes Agent skill definition
└── examples/
    ├── sample_fake.log               # synthetic log (RFC 5737 test IPs only)
    └── expected_workflow.md
```

## Threat Model & Privacy Boundary

| Data / action | Stays local | Still reaches cloud API |
| --- | --- | --- |
| Raw file contents via `qwen_auto.py --file <path>` (or `ask_local.py --prompt-file`) | Yes — read locally, posted only to `127.0.0.1:8080` | No |
| Local model output (`local_outputs/*.md`) | Yes — written to disk only | Only if you pass `--stdout` or manually read the file back into chat |
| Inline text passed via `--prompt "..."` or `--stdin` | No | Yes — the inline text itself is in the cloud tool call |
| File paths, filenames, byte/token counts | No | Yes — CLI arguments, the confirmation line, and tool logs include them |
| System prompt (`prompts/purple_team.txt`) | Yes — injected by the local script | Only if you also paste its contents into a cloud prompt |
| Cloud-side planning / code edits | No | Yes — anything typed into the cloud planner |

Rule of thumb: use `--file` for anything sensitive, never pass `--stdout`, and
do not read `local_outputs/` back into chat unless you explicitly choose to.
Treat the loopback endpoint as trusted-local only: any process on your machine
can reach `127.0.0.1:8080`, so do not expose it beyond loopback.

## Engineering Decisions

- **Zero-dependency Python stdlib watcher.** `qwen_auto.py` and `ask_local.py`
  use only the standard library (`argparse`, `json`, `os`, `shutil`, `time`,
  `urllib`, `pathlib`), so there is nothing to `pip install` and no supply-chain
  surface for a tool that handles sensitive local data.
- **0.6s file-stability check.** The watcher skips dotfiles and
  `.tmp`/`.part`/`.crdownload` files, ignores zero-byte files, and requires the
  file size to remain unchanged across 0.6s before processing — this avoids
  racing against a browser or copy that is still writing.
- **Quarantine instead of silent loss.** Successful inbox items move to
  `inbox/done/<stem>_<unix_s><ext>`; failures move to
  `inbox/failed/<stem>_<unix_s><ext>` with a companion `.error.txt` recording
  the exception, so bad inputs can be triaged without re-running blind.
- **Opt-in `--stdout` gate (default off).** The wrapper prints only
  `Saved <N> tokens -> <path>` by default. `--stdout` is an explicit, documented
  escape hatch with a privacy warning in `--help`.
- **Context guardrail: `--max-chars 28000`.** Input is truncated at 28,000
  characters to stay comfortably inside the default `16384`-token server
  context, leaving room for the system prompt, instruction, and generation.
  `.log` inputs (and `--tail`) keep the tail; other files keep the head, and a
  `[Truncated: ...]` notice is appended. For tighter VRAM, run
  `start-all.ps1 -ContextSize 8192` and lower `--max-chars` accordingly.
- **Explicit `--port 8080` pin.** Newer `llama.cpp` builds default to port
  `9931`; both the launcher and scripts pin `http://127.0.0.1:8080` (override
  via `LOCAL_LLM_URL`) so startup and client stay in sync.
- **Prefix-caching awareness.** `llama-server` enables prompt/prefix caching by
  default; the stable system prompt is sent as the first message so repeated
  runs reuse the cached prefix. The payload intentionally omits non-standard
  fields (such as `cache_prompt`) to stay compatible across server builds.
- **Filename-driven modes.** Inbox filenames can set the mode/thinking via
  `red_`, `blue_`, `script_`, `triage_`, `purple_` and `think_` prefixes (or
  `.red.`, `.think.` tokens), so batch drops need no CLI flags.
- **Thinking mode is opt-in.** `--think` switches sampling to temperature 0.6 /
  top-p 0.95, enables `enable_thinking`, and raises the default token budget to
  8192; if the response has reasoning but empty content, the saved file is
  clearly marked `[Incomplete reasoning ...]` instead of being blank.

## Model-Agnostic Hardware Note

Tested with a local 4B Q6_K quantized GGUF model on an RTX 4050 Laptop GPU via
Vulkan. The scripts do not hardcode a model name or file: any GGUF served by an
OpenAI-compatible `llama-server` works. The default payload model name is
`local-model` (override with `LOCAL_LLM_MODEL` or `--model`; `llama-server`
serves whichever model it was launched with).

## Quickstart

No binaries or model weights are bundled. Bring your own:

1. **Install `llama.cpp` externally** (WinGet or upstream releases), e.g.:

   ```powershell
   winget install ggml.llamacpp
   ```

   Ensure `llama-server` is on `PATH`, or set `LLAMA_SERVER_EXE` to the full
   executable path.

2. **Point to your GGUF model** (not included):

   ```powershell
   $env:LOCAL_MODEL_PATH = "<USER_HOME>/models/your-model.gguf"
   $env:LOCAL_AI_HOME   = "<REPO_DIR>"    # optional; defaults to repo root detection
   ```

3. **Start the server (if needed) and the inbox watcher:**

   ```powershell
   powershell -ExecutionPolicy Bypass -File "<REPO_DIR>/scripts/start-all.ps1"
   # tighter VRAM: -ContextSize 8192      different port: -Port 8080
   ```

   `start-all.ps1` starts `llama-server` minimized only if
   `http://127.0.0.1:8080/v1/models` is not already answering, polls for up to
   60s, then runs `qwen_auto.py --watch --notify` (add `-OpenOutputs` to pass
   `--open`).

4. **Optional PowerShell helpers:** paste the block from
   `scripts/powershell_profile_snippet.ps1` into `$PROFILE` (see the header
   comments; if profiles are blocked, run
   `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` yourself). This gives
   you `qwen-start` and `qwen` (`qwen "prompt" -Mode script`,
   `qwen -File path -Think -Open`, pipeline input, `qwen -Clip`).

5. **Install the Hermes skill (optional):** copy `hermes-skill/SKILL.md` to
   `<USER_HOME>/.hermes/skills/local-qwen/SKILL.md` and adjust placeholders.

6. **Run a task:**

   ```bash
   python <REPO_DIR>/scripts/qwen_auto.py --file "<path>" --mode purple
   python <REPO_DIR>/scripts/qwen_auto.py --prompt "Short task" --mode script
   ```

   Before publishing your fork, replace `s3vtyq` in `LICENSE` and
   `hermes-skill/SKILL.md`, and `<REPO_DIR>` / `<USER_HOME>` placeholders with
   your own values where needed.

## Verification Steps

Offline checks (no server required):

```bash
python -m py_compile <REPO_DIR>/scripts/qwen_auto.py
python -m py_compile <REPO_DIR>/scripts/ask_local.py
python <REPO_DIR>/scripts/qwen_auto.py --help
python <REPO_DIR>/scripts/ask_local.py --help
```

PowerShell parse check (does not execute the script):

```powershell
$errors = $null
[System.Management.Automation.Language.Parser]::ParseFile(
  "<REPO_DIR>\scripts\start-all.ps1", [ref]$null, [ref]$errors)
$errors.Count   # expect 0
```

Synthetic smoke test (server running, no `--stdout`):

```bash
python <REPO_DIR>/scripts/qwen_auto.py --file "<REPO_DIR>/examples/sample_fake.log" --mode triage
```

Expect one `Saved <N> tokens -> <USER_HOME>/local_outputs/sample_fake_<unix_ms>.md`
line. Output files are written to disk and are git-ignored.

## Limitations & Responsible Use

- For **authorized lab, CTF, and defensive-testing environments only**. You are
  responsible for having permission for every target, log, binary, or dataset.
- Small (4B-class) models can hallucinate flags, CVE IDs, CLI flags, offsets, or
  registry keys. Treat inline `[VERIFY]` markers in outputs as mandatory, run
  `py_compile` on generated scripts, and validate results in an isolated VM.
- The wrapper reduces accidental leakage; it cannot stop you from pasting
  private data into the cloud planner yourself or enabling `--stdout`.
- No warranty; see `LICENSE`.
