# Skill Specification v1.0

## File Format: Hybrid Markdown + Python Hook

```
skills/
  red/
    skill.md          # Required: frontmatter + system prompt
    hooks.py          # Optional: preprocess(), postprocess(), validate()
  blue/
    skill.md
    hooks.py
  ...
```

---

## skill.md — Frontmatter Schema

```yaml
---
name: string                    # unique skill ID (directory name)
version: semver                 # e.g., "1.0.0"
description: string             # one-line summary
mode: interactive | batch | auto # default: auto (adapts to caller)
requires:                       # harness injects these
  - gpu_info                    # from GPU_DIAGNOSE
  - file_content                # preprocessed input
  - skill_output                # previous skill's output (chaining)
tools:                          # allowed tool functions
  - read_file
  - run_cmd
  - network
  - shell
dangerous: boolean              # default: false
confirm_dangerous: boolean      # default: true (requires user "Run it")
requires_sandbox: boolean       # default: false
gpu_profile: auto | low | medium | high | max  # default: auto
model_params:                   # Jinja2 templates, filled by GPU_DIAGNOSE
  temperature: number
  top_p: number
  max_tokens: "{{ gpu.ctx * 0.5 }}"
  enable_thinking: boolean
  presence_penalty: number
  repeat_penalty: number
input:
  truncate_chars: number        # default: 28000
  tail_by_default: boolean      # default: false
  parsers: []                   # custom parsers: pcap, elf, hex, json, yaml
output:
  format: markdown | json | yaml | sigma | yara
  sections: []                  # expected sections: reasoning, answer, sigma, yara, code
---
```

---

## System Prompt (Markdown Body)

Everything after frontmatter is the system prompt. Supports `{{ var }}` templates:

```markdown
You are a {{ mode }} {{ name }} operator.

GPU: {{ gpu.vendor }} {{ gpu.vram_gb }}GB (est. {{ gpu.tps_est }} tok/s)
Context: {{ gpu.ctx }} | Layers: {{ gpu.ngl }} | Quant: {{ gpu.quant }}

{{#if dangerous}}
⚠️ DANGEROUS MODE: Code execution requires explicit user confirmation.
{{/if}}
```

---

## hooks.py — Optional Python Hooks

```python
# All hooks optional; harness calls if present

def preprocess(file_path: Path, content: str, config: dict) -> str:
    """Transform raw input before sending to model.
    Return processed string."""
    ...

def postprocess(model_output: str, config: dict) -> dict:
    """Parse model output into structured sections.
    Return dict: {'reasoning': '...', 'answer': '...', 'sigma': '...', 'yara': '...'}"""
    ...

def validate(model_output: str, config: dict) -> tuple[bool, str]:
    """Validate output meets skill contract.
    Return (ok, error_message)."""
    ...

def on_dangerous(action: str, args: dict, confirm: callable) -> bool:
    """Called when dangerous op requested.
    Return True if confirmed (via confirm()), False to abort."""
    ...
```

---

## GPU_DIAGNOSE Output Contract

```json
{
  "vendor": "nvidia|amd|intel|apple|unknown",
  "device_name": "RTX 4050 Laptop GPU",
  "vram_gb": 6,
  "compute_capability": "8.9",
  "driver_version": "560.94",
  "backend": "cuda|rocm|metal|vulkan|cpu",
  "ctx": 16384,
  "ngl": 99,
  "quant": "q4_k_m",
  "tps_est": 12.3,
  "flags": ["-fa", "-ctk q8_0", "-ctv q8_0"],
  "profiles": {
    "low":    {"ctx": 4096,  "ngl": 20, "quant": "q4_k_m"},
    "medium": {"ctx": 8192,  "ngl": 50, "quant": "q4_k_m"},
    "high":   {"ctx": 16384, "ngl": 99, "quant": "q4_k_m"},
    "max":    {"ctx": 32768, "ngl": 99, "quant": "q8_0"}
  }
}
```

---

## Skill Resolution Order

1. **Project skills** (`.sec-copilot/skills/`) — highest priority
2. **Global skills** (`~/.config/sec-copilot/skills/`)
3. **Built-in skills** (bundled with package)

Override: Project skill with same `name` replaces global.

---

## Routing Rules (Watcher)

| Input | Skill Selected |
|-------|----------------|
| `inbox/red/case.log` | `red` (directory) |
| `inbox/blue/think_alert.log` | `blue` + `think` (prefix wins) |
| `inbox/triage/red_case.log` | `red` (prefix wins over directory) |
| `inbox/unknown/x.log` | `purple` (default) |

---

## Safety Contract

| Skill Property | Harness Behavior |
|----------------|------------------|
| `dangerous: false` | No extra checks |
| `dangerous: true, confirm_dangerous: true` | Prompt user "Run it?" before executing generated code |
| `dangerous: true, confirm_dangerous: false` | Execute but log warning |
| `requires_sandbox: true` | Route to VM/container (not implemented yet → error) |
| `tools: []` | Only declared tools available; others raise |

---

## Global Safety (Always Active)

Scans **both** user input AND model output for:
- Windows API: `CreateRemoteThread`, `WriteProcessMemory`, `VirtualAlloc`, `VirtualProtect`
- Linux: `ptrace`, `process_vm_writev`, `memfd_create`
- Shellcode patterns: `\x90\x90`, `\xcc`, `execve`, `/bin/sh`
- Python: `eval(`, `exec(`, `compile(`, `subprocess.run(`, `os.system(`
- PowerShell: `Invoke-Expression`, `iex`, `Start-Process`, `[System.Reflection.Assembly]`

Action: Block request / redact output / require `--confirm`