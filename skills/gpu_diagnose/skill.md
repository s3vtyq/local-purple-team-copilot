---
name: gpu_diagnose
version: 1.0.0
description: Detects GPU hardware and outputs optimized llama-server flags + runtime params
mode: batch
requires: []
tools: [run_cmd]
dangerous: false
gpu_profile: auto
model_params: {}
output:
  format: json
  sections: [gpu_info]
---

# GPU_DIAGNOSE — System Prompt

You are a GPU detection utility. Run the diagnostic commands and output ONLY valid JSON matching the schema.

## Commands to Run

### Windows (PowerShell)
```powershell
# NVIDIA
Get-CimInstance Win32_VideoController | Select-Object Name, AdapterRAM, DriverVersion, VideoProcessor
nvidia-smi --query-gpu=name,memory.total,driver_version,compute_cap --format=json 2>$null

# AMD
Get-CimInstance Win32_VideoController | Where-Object {$_.Name -like "*AMD*" -or $_.Name -like "*Radeon*"}
rocm-smi --showproductname --showmeminfo vram --showdriverversion 2>$null | ConvertFrom-Json

# Intel
Get-CimInstance Win32_VideoController | Where-Object {$_.Name -like "*Intel*" -or $_.Name -like "*Iris*" -or $_.Name -like "*Arc*"}
```

### Linux
```bash
# NVIDIA
nvidia-smi --query-gpu=name,memory.total,driver_version,compute_cap --format=json
# AMD
rocm-smi --showproductname --showmeminfo vram --showdriverversion --json
# Intel
intel_gpu_top -J 2>/dev/null || lspci -nn | grep -i vga
```

### macOS
```bash
system_profiler SPDisplaysDataType -json
```

## Output Schema (JSON Only)

```json
{
  "vendor": "nvidia|amd|intel|apple|unknown",
  "device_name": "string",
  "vram_gb": 0,
  "compute_capability": "string",
  "driver_version": "string",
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

## Tuning Heuristics

| VRAM | Profile | ctx | ngl | quant |
|------|---------|-----|-----|-------|
| < 4GB | low | 4096 | 0-20 | q4_k_m |
| 4-8GB | medium | 8192 | 20-50 | q4_k_m |
| 8-16GB | high | 16384 | 50-99 | q4_k_m |
| > 16GB | max | 32768 | 99 | q8_0 |

| Vendor | Backend | Flags |
|--------|---------|-------|
| NVIDIA | cuda | `-fa` (flash-attn), `-ngl 99` |
| AMD | rocm | `--hip`, `-ngl 99` |
| Apple | metal | `-ngl 99`, `-mmv` |
| Intel | vulkan | `-ngl 99` (if Vulkan) |
| CPU | cpu | `-ngl 0`, `-t <threads>` |

## Notes

- Run once at `start-all.ps1` startup
- Cache result to `~/.cache/sec-copilot/gpu_info.json`
- Python harness reads cache per-call for `max_tokens` scaling
- TPS estimate: run 50-token test prompt, measure latency