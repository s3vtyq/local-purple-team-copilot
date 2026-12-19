# CLAUDE.md — sec-copilot Preferences

> **Updated**: 2026-12-19
> **Source**: User grilling session — personal private project

---

## 🎯 Project Identity

- **Type**: Personal private toolkit for security research (red + blue + research workflows)
- **Deployment**: Single-file drop / air-gapped capable (stdlib-first), optional pipx package
- **Platforms**: True cross-platform (Windows primary, Linux/macOS equal)
- **Threat Model**: L2 (credential-aware) + L3 (malware/exploit handling opt-in)
- **Core Philosophy**: Privacy-first (raw-to-disk), convention over config, stdlib-first

---

## 🧠 Skill System Architecture

### Skill Storage & Versioning
- **Global**: `~/.config/sec-copilot/skills/` (user-installed)
- **Project**: `.sec-copilot/skills/` (per-repo override, wins over global)
- **Format**: Hybrid — Markdown frontmatter + optional Python hook
- **Versioning**: Git-tracked in each location; no lockfile needed for personal use

### Skill Structure
```markdown
---
name: red
version: 1.0.0
description: Red team operator — recon, exploit dev, privilege escalation
mode: interactive  # or batch
requires: [gpu_info]
tools: [read_file, run_cmd]
dangerous: true
confirm_dangerous: true
gpu_profile: auto  # auto|low|medium|high|max
model_params:
  temperature: 0.6
  top_p: 0.95
  max_tokens: "{{ gpu.ctx * 0.5 }}"
  enable_thinking: true
---

# System Prompt

You are a senior Red Team operator...
```

### Skill Capabilities (What a Skill Controls)
| Category | Controlled |
|----------|------------|
| Persona | System prompt |
| Model params | temp, top_p, max_tokens, thinking, penalties |
| GPU tuning | `gpu_profile` → context, ngl, quant, flags |
| Tools | Allowlist (`read_file`, `run_cmd`, `network`, `shell`) |
| Safety | `dangerous`, `confirm_dangerous`, `requires_sandbox` |
| I/O | Pre/post processors (Python hooks) |
| Routing | Directory (`inbox/red/`) + prefix (`red_`, `think_`) |

---

## ⚡ GPU_DIAGNOSE — Dual Execution

| When | Where | Output |
|------|-------|--------|
| **At llama-server launch** | `start-all.ps1` (PowerShell) | Server flags: `-ngl`, `-c`, `-fa`, `-ctk`, `-ctv`, quantization |
| **Per-call (Python)** | `qwen_auto.py` / `ask_local.py` | Runtime params: `max_tokens`, `timeout`, `batch_size` |

**Detects**: Vendor, VRAM, compute capability, driver version, TPS baseline
**Output**: JSON → injected into skill `model_params` templates (`{{ gpu.ctx }}`, `{{ gpu.tps_est }}`)

---

## 🛡️ Safety System

| Layer | Mechanism |
|-------|-----------|
| **Global (always-on)** | Static analysis: blocks shellcode, `CreateRemoteThread`, `eval(`, `exec(`, `subprocess.run(` in prompts AND model outputs |
| **Per-skill opt-in** | `dangerous: true` → requires `--confirm` / user "Run it" / "Proceed" |
| **Sandbox routing** | `requires_sandbox: true` → harness routes to VM/container (future) |
| **Tool allowlist** | Skill declares `tools: []` — harness enforces |

---

## 📁 Directory & Routing

```
inbox/
  red/
    case001.log           → skill=red (directory)
    think_exploit.txt     → skill=red + think (prefix overrides)
  blue/
    sigma.yml             → skill=blue
  triage/
    alert.json            → skill=triage
  .processing/            # per-file locks
  .watcher.lock           # singleton
```

**Conflict rule**: Filename prefix (`red_`, `blue_`, `think_`) wins over directory.

---

## 🔄 Interactive vs Batch

| Mode | Trigger | Latency | Tokens | Output |
|------|---------|---------|--------|--------|
| **Interactive** | `--prompt`, `--file`, `--stdin` | < 30s | Full context | Rich, explanatory Markdown |
| **Batch/Watch** | `--watch` | < 5min/file | Truncated (28k) | Structured, minimal |

**Single skill** with `mode: interactive|batch` param — skill adapts behavior.

---

## 📤 Output Contracts

- **Primary**: Markdown with structured sections (`# Reasoning`, `# Answer`, `# Sigma`, `# YARA`)
- **Parsing**: Regex-based section extraction (no strict JSON Schema — loose, model-friendly)
- **Chaining**: Skill B reads Skill A's output file, extracts sections it needs

---

## 🔧 Harness Interface (What Python Provides to Skills)

```python
{
    "gpu_info": {...},           # from GPU_DIAGNOSE
    "file_content": "...",       # preprocessed (truncated, parsed)
    "skill_output": {...},       # previous skill's parsed sections
    "tools": {...},              # allowed tool functions
    "confirm": callable,         # prompts user for dangerous ops
    "config": {...},             # resolved config (env + CLI + skill)
}
```

---

## 📋 Personalization Decisions Log

| Date | Decision | Rationale |
|------|----------|-----------|
| 2026-12-19 | Hybrid skill format (MD frontmatter + Python hook) | Human-readable, git-diffable, extensible |
| 2026-12-19 | Dual GPU_DIAGNOSE (PS + Python) | Server flags at launch + runtime params per call |
| 2026-12-19 | Global safety + per-skill dangerous opt-in | Defense in depth, user control for research |
| 2026-12-19 | Prefix wins over directory routing | Explicit intent > implicit location |
| 2026-12-19 | Single skill with mode param | Less duplication, consistent behavior |
| 2026-12-19 | Markdown sections over JSON Schema | Model-friendly, human-readable, flexible |

---

## 🚫 Anti-Patterns (What We Don't Do)

- ❌ No cloud API keys in repo or config
- ❌ No `--stdout` default on (privacy boundary)
- ❌ No auto-execution of model-generated code
- ❌ No third-party deps in air-gapped path
- ❌ No silent failures — warn, don't swallow
- ❌ No hardcoded model paths or server URLs