# sec-copilot

**Local-first LLM security copilot** — runs entirely on your machine via `llama-server`. Cloud assistants (or you) send tasks; answers write to Markdown files on disk. Nothing leaves your machine unless you explicitly pass `--stdout`.

Built for security research: red team, blue team, purple team, malware analysis, forensics, exploit development, reconnaissance, triage, and automation scripting.

---

## Architecture

```mermaid
flowchart TB
    %% Cloud side
    subgraph Cloud["☁️ Cloud Assistant (optional)"]
        User["User / Cloud AI"]
    end

    %% Local trust boundary
    subgraph Local["🔒 Local Machine (Trust Boundary)"]
        direction TB

        %% Entry points
        CLI["CLI Entry Points"]
        QwenAuto["scripts/qwen_auto.py\n(one-shot + watcher)"]
        AskLocal["scripts/ask_local.py\n(simple fallback)"]
        StartAll["scripts/start-all.ps1\n(launcher)"]

        %% Core components
        Inbox["📥 inbox/\n(watcher polls 2s)"]
        Router["Skill Router\n(prefix + directory)"]
        Skills["🧠 Skills (10 built-in)"]
        Safety["🛡️ Safety System\n(global + per-skill)"]
        GPU["⚡ GPU_DIAGNOSE\n(dual: PS + Python)"]

        %% Model server
        LlamaServer["🦙 llama-server\n127.0.0.1:8080\n(GGUF model)"]

        %% Output
        Output["📤 ~/local_outputs/\n*.md files"]
        Done["✅ inbox/done/"]
        Failed["❌ inbox/failed/"]

        %% Config
        GlobalConfig["~/.config/sec-copilot/\nskills/, gpu_cache.json, tests/"]
        ProjectConfig[".sec-copilot/\nskills/ (override)"]
    end

    %% Connections
    User -->|task + file path| CLI
    CLI --> QwenAuto
    CLI --> AskLocal
    StartAll --> LlamaServer
    StartAll --> QwenAuto

    QwenAuto -->|poll| Inbox
    Inbox -->|route| Router
    Router -->|prefix: red_ blue_ etc.| Skills
    Router -->|dir: red/ blue/ etc.| Skills
    Skills -->|model params| GPU
    Skills -->|safety check| Safety
    Skills -->|POST /v1/chat/completions| LlamaServer
    LlamaServer -->|completion| Skills
    Skills -->|postprocess| Safety
    Skills -->|write| Output
    Inbox -->|move| Done
    Inbox -->|error| Failed

    GlobalConfig -.->|skills + gpu cache| Skills
    GlobalConfig -.->|gpu cache| GPU
    ProjectConfig -.->|override skills| Skills

    style Local fill:#f5f5ff,stroke:#333,stroke-width:2px
    style Cloud fill:#fff5f5,stroke:#333,stroke-width:1px,stroke-dasharray: 5 5
    style Safety fill:#ffe6e6,stroke:#c00,stroke-width:2px
    style GPU fill:#e6ffe6,stroke:#080,stroke-width:2px
```

---

## Directory Structure

```
sec-copilot/
├── README.md
├── CLAUDE.md                    # AI preferences & project decisions
├── LICENSE
├── .gitignore
├── scripts/
│   ├── qwen_auto.py             # Main CLI: one-shot + inbox watcher
│   ├── ask_local.py             # Simple fallback (no watcher, no system prompt)
│   ├── start-all.ps1            # Starts llama-server + watcher (Windows)
│   ├── powershell_profile_snippet.ps1
│   ├── skill_creator.py         # Agent: create skills from templates/NL
│   ├── skill_verify.py          # Agent: verify skills (static + dry-run)
│   └── skill_tester.py          # Agent: run llama-server + test suite
├── prompts/
│   └── purple_team.txt          # Default system prompt (legacy)
├── skills/                      # Built-in skills (git-tracked)
│   ├── SPEC.md                  # Skill specification v1.0
│   ├── gpu_diagnose/            # Hardware detection (system skill)
│   ├── safety/                  # Global safety guard (system skill)
│   ├── red/                     # Red team / offensive ops
│   ├── blue/                    # Blue team / defensive ops
│   ├── triage/                  # Alert triage & enrichment
│   ├── script/                  # Security automation (stdlib-only)
│   ├── purple/                  # Purple team exercises
│   ├── recon/                   # Reconnaissance & OSINT
│   ├── forensics/               # DFIR (memory, disk, timeline)
│   ├── malware/                 # Malware analysis (static/dynamic)
│   ├── exploit-dev/             # Vulnerability research & PoC
│   └── think/                   # Deep reasoning & architecture
├── examples/
│   ├── sample_fake.log          # Sample log (RFC 5737 IPs only)
│   └── expected_workflow.md
├── tests/
│   └── test_qwen_auto.py        # Unit tests (stdlib unittest)
└── hermes-skill/                # Hermes Agent integration (legacy)
    └── SKILL.md
```

---

## Skill System (Core)

Each skill is a **self-contained directory** with:

| File | Purpose |
|------|---------|
| `skill.md` | YAML frontmatter + system prompt (Markdown) |
| `hooks.py` | Optional: `preprocess()`, `postprocess()`, `validate()` |

### Skill Frontmatter (controls everything)

```yaml
---
name: red
version: "1.0"
description: Red team / offensive security operations
tags: [offensive, exploitation, initial-access]
model:
  temperature: 0.2
  top_p: 0.9
  max_tokens: 8192
  reasoning: { enabled: true, budget: 4096 }
  gpu_layers: -1
  context: 16384
tools: [read, write, exec, net]           # allowlist
safety:
  dangerous: true                          # requires confirmation
  confirm: true
io:
  input: stdin
  output: file
  format: markdown
routing:
  inbox_prefix: red_                       # filename prefix
  directories: [red]                       # or directory name
---
# System prompt follows...
```

### Built-in Skills (10)

| Skill | Purpose | Dangerous | Routing |
|-------|---------|-----------|---------|
| `red` | Offensive ops (recon → impact) | ✅ | `red_` / `red/` |
| `blue` | Defensive (detection, hunt, response) | ❌ | `blue_` / `blue/` |
| `triage` | Alert enrichment & prioritization | ❌ | `triage_` / `triage/` |
| `script` | Automation (stdlib, cross-platform) | ❌ | `script_` / `script/` |
| `purple` | Adversary emulation & validation | ✅ | `purple_` / `purple/` |
| `recon` | Passive/active reconnaissance | ❌ | `recon_` / `recon/` |
| `forensics` | DFIR (memory, disk, logs) | ❌ | `forensics_` / `forensics/` |
| `malware` | Static/dynamic/behavioral analysis | ✅ | `malware_` / `malware/` |
| `exploit-dev` | Vuln research & PoC development | ✅ | `exploit_` / `exploit-dev/` |
| `think` | Deep reasoning, planning, architecture | ❌ | `think_` / `think/` |

### System Skills (2)

| Skill | Purpose |
|-------|---------|
| `gpu_diagnose` | Detects GPU (vendor, VRAM, compute cap, driver) → outputs JSON cache + llama-server flags |
| `safety` | Global static analysis (5 threat categories) + per-skill dangerous opt-in |

---

## Skill Routing

```
inbox/
├── red/
│   └── case001.log          → skill=red (directory match)
├── think_exploit.txt        → skill=red + thinking (prefix wins)
├── blue_sigma.yml           → skill=blue (prefix match)
├── triage_alert.json        → skill=triage
└── .processing/             # per-file locks
    └── case001.log.lock
```

**Priority:** filename prefix (`red_`, `blue_`, `think_`, etc.) > directory name.

---

## GPU_DIAGNOSE (Dual Execution)

| When | Where | Output |
|------|-------|--------|
| **At llama-server launch** | `start-all.ps1` (PowerShell) | Server flags: `-ngl`, `-c`, `-fa`, `-ctk`, `-ctv`, quantization |
| **Per-call (Python)** | `qwen_auto.py` / `ask_local.py` | Runtime params: `max_tokens`, `timeout`, `batch_size` |

**Cache:** `~/.cache/sec-copilot/gpu_info.json` (or project `.sec-copilot/gpu_cache.json`)

**Templates in skill model params:**
```yaml
model:
  max_tokens: "{{ gpu.ctx * 0.5 }}"
  temperature: "{{ 0.7 if gpu.vram_mb > 8000 else 0.2 }}"
```

---

## Safety System (Defense in Depth)

| Layer | Mechanism |
|-------|-----------|
| **Global (always-on)** | Static analysis blocks: shellcode, `CreateRemoteThread`, `eval(`, `exec(`, `subprocess.run(` in prompts AND model outputs |
| **Per-skill opt-in** | `dangerous: true` → requires explicit user confirmation |
| **Sandbox routing** (future) | `requires_sandbox: true` → harness routes to VM/container |
| **Tool allowlist** | Skill declares `tools: []` — harness enforces |

---

## Quickstart

### Prerequisites
- Python 3.10+
- PowerShell (Windows) / Bash (Linux/macOS)
- `llama-server` (from `llama.cpp`) + GGUF model
- **No third-party Python packages** (stdlib only)

### Install & Run

```powershell
# 1. Install llama.cpp
winget install ggml.llamacpp

# 2. Set model path
$env:LOCAL_MODEL_PATH = "$HOME\models\qwen2.5-7b-instruct-q4_k_m.gguf"

# 3. Start server + watcher
powershell -ExecutionPolicy Bypass -File scripts\start-all.ps1
# Options: -ContextSize 8192 -Port 9090 -OpenOutputs
```

```bash
# 4. Run a task (one-shot)
python scripts/qwen_auto.py --file examples/sample_fake.log --mode triage
python scripts/qwen_auto.py --prompt "Write a Sigma rule for T1059.001" --mode blue
python scripts/qwen_auto.py --think --prompt "Analyze this architecture" --mode think

# 5. Or drop files in inbox/ for batch processing
echo "Analyze this log" > inbox/triage_myalert.log
# Watcher picks it up, routes to triage skill, writes output to ~/local_outputs/
```

### Environment Variables

| Variable | Default | Purpose |
|----------|---------|---------|
| `LOCAL_AI_HOME` | repo root (if `prompts/` exists) | Config root |
| `LOCAL_OUT_DIR` | `~/local_outputs` | Output directory |
| `LOCAL_INBOX_DIR` | `<LOCAL_AI_HOME>/inbox` | Watcher input directory |
| `LOCAL_LLM_URL` | `http://127.0.0.1:8080/v1/chat/completions` | llama-server endpoint |
| `LOCAL_LLM_MODEL` | `local-model` | Model name (informational) |

---

## CLI Reference

### `qwen_auto.py` (Main)

| Flag | Description |
|------|-------------|
| `--file <path>` | Input file (truncated to 28k chars default) |
| `--prompt "..."` | Inline prompt |
| `--stdin` | Read from stdin |
| `--mode <name>` | Skill: `red`, `blue`, `triage`, `script`, `purple`, `recon`, `forensics`, `malware`, `exploit-dev`, `think` |
| `--think` | Enable thinking mode (8192 tokens) |
| `--watch` | Run inbox watcher (polls every 2s) |
| `--max-tokens <n>` | Override token limit |
| `--max-chars <n>` | Input truncation limit (0 = off) |
| `--tail` | Keep end of file instead of start |
| `--out-dir <path>` | Output directory |
| `--inbox <path>` | Watcher inbox directory |
| `--url <url>` | llama-server URL (default: loopback) |
| `--timeout <s>` | Request timeout (default: 300s) |
| `--open` | Open output file after write |
| `--notify` | Desktop notification on completion |
| `--stdout` | Print to stdout (bypasses privacy) |
| `--system-file <path>` | Override system prompt file |

### `ask_local.py` (Fallback)

| Flag | Description |
|------|-------------|
| `--prompt-file <path>` | Input file (no truncation) |
| `--prompt "..."` | Inline prompt |
| `--think` | Enable thinking |
| `--out-dir <path>` | Output directory |
| `--max-tokens <n>` | Token limit |
| `--timeout <s>` | Request timeout |
| `--url <url>` | llama-server URL |
| `--stdout` | Print to stdout |

### Skill Agents

```bash
# Create skill from template
python -m scripts.skill_creator create my_skill --template red --output skills

# Create custom skill (NL-style skeleton)
python -m scripts.skill_creator create custom --description "My skill" --tags "tag1,tag2" --dangerous

# List templates
python -m scripts.skill_creator list

# Verify skill (static + hooks + GPU templates)
python -m scripts.skill_verify verify red --gpu-cache ~/.config/sec-copilot/gpu_cache.json

# Verify all skills
python -m scripts.skill_verify all --skills-dir skills

# Test suite (manages llama-server lifecycle)
python -m scripts.skill_tester test \
  --manage-server \
  --server-path llama-server \
  --model models/qwen2.5-7b-instruct-q4_k_m.gguf \
  --no-safety

# Smoke test (server must be running)
python -m scripts.skill_tester smoke
```

---

## Privacy Model

| Data | Stays Local | Reaches Cloud |
|------|-------------|---------------|
| File contents (`--file`, `--prompt-file`) | ✅ Sent only to loopback server | ❌ |
| Saved answers (`~/local_outputs/*.md`) | ✅ Written to disk | ❌ Unless `--stdout` or manual paste |
| Inline `--prompt "..."` / `--stdin` | ❌ In shell history/command | ✅ |
| File paths, names, token counts | ❌ In commands/logs | ✅ |
| System prompt (`prompts/purple_team.txt`) | ✅ Read locally | ❌ Unless pasted |

**Defaults:** `--stdout` OFF, watcher ignores `--stdout`, server binds `127.0.0.1` only.

---

## Security Features (Hardened)

- **Singleton watcher lock** — `.watcher.lock` with PID + stale detection
- **Per-file processing locks** — `.processing/` prevents duplicate work
- **Atomic moves** — `os.replace()` with cross-filesystem fallback
- **Separate connect/read timeouts** — read timeout scales with `max_tokens`
- **Path traversal protection** — allowed roots: CWD + `AI_HOME`
- **Loopback URL validation** — warns on non-`127.0.0.1`/`::1`
- **Credential sanitization** — `user:pass@host` stripped from errors
- **10MB file size limit** — prevents memory exhaustion
- **Stdlib-only** — air-gapped deployment ready

---

## Tests

```bash
# Unit tests (no server needed)
python -m pytest tests/test_qwen_auto.py -v

# Syntax check
python -m py_compile scripts/qwen_auto.py scripts/ask_local.py
python -m py_compile scripts/skill_creator.py scripts/skill_verify.py scripts/skill_tester.py

# PowerShell parse check
pwsh -c "$e=$null; [System.Management.Automation.Language.Parser]::ParseFile('scripts/start-all.ps1',[ref]$null,[ref]$e); $e.Count"
```

---

## Extending Skills

### Add a Custom Skill (Project Override)

```bash
# Project skills override global (.sec-copilot/skills/ wins)
mkdir -p .sec-copilot/skills/my_custom
# Create skill.md + hooks.py
```

### Skill Development Workflow

```bash
# 1. Create from template
python -m scripts.skill_creator create my_red --template red --output .sec-copilot/skills

# 2. Edit skill.md (frontmatter + prompt) and hooks.py

# 3. Verify
python -m scripts.skill_verify verify my_red

# 4. Test with real model
python -m scripts.skill_tester test --skills my_red --manage-server --model <path>
```

---

## Configuration Files

| File | Location | Purpose |
|------|----------|---------|
| `CLAUDE.md` | Repo root | AI preferences, architecture decisions |
| `skills/SPEC.md` | `skills/` | Complete skill specification v1.0 |
| `gpu_cache.json` | `~/.config/sec-copilot/` or `.sec-copilot/` | GPU_DIAGNOSE output |
| `test_run_*.json` | `~/.config/sec-copilot/tests/` | Skill Tester results |

---

## Responsible Use

- ✅ Authorized labs, CTFs, systems you own
- ✅ Research, detection engineering, automation
- ❌ Unauthorized targeting, production systems without permission
- ⚠️ Small models hallucinate flags, CVEs, offsets — verify before trusting
- ⚠️ Generated scripts: run `py_compile`, test in isolated VM
- ⚠️ Privacy boundary only works if you don't paste secrets into cloud chat

---

## License

MIT — see `LICENSE`. No warranty.