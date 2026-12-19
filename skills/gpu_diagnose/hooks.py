"""GPU_DIAGNOSE hooks — runs detection, caches result, applies profile."""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


CACHE_PATH = Path.home() / ".cache" / "sec-copilot" / "gpu_info.json"


def _run(cmd: list[str], timeout: int = 10) -> str:
    try:
        return subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout, check=False
        ).stdout.strip()
    except Exception:
        return ""


def _detect_windows() -> dict[str, Any]:
    info = {"vendor": "unknown", "device_name": "", "vram_gb": 0, "driver_version": "", "compute_capability": ""}

    # Try nvidia-smi first (most reliable)
    out = _run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version,compute_cap", "--format=json"])
    if out:
        try:
            data = json.loads(out)
            gpu = data["gpu"][0]
            info.update({
                "vendor": "nvidia",
                "device_name": gpu["name"],
                "vram_gb": int(gpu["memory.total"].split()[0]) // 1024,
                "driver_version": gpu["driver_version"],
                "compute_capability": gpu["compute_cap"],
            })
            return info
        except Exception:
            pass

    # Try WMI
    ps_cmd = [
        "powershell", "-NoProfile", "-Command",
        "Get-CimInstance Win32_VideoController | Select-Object Name, AdapterRAM, DriverVersion, VideoProcessor | ConvertTo-Json"
    ]
    out = _run(ps_cmd)
    if out:
        try:
            gpus = json.loads(out)
            if not isinstance(gpus, list):
                gpus = [gpus]
            for gpu in gpus:
                name = (gpu.get("Name") or "").lower()
                ram = gpu.get("AdapterRAM") or 0
                if ram:
                    info["vram_gb"] = max(info["vram_gb"], ram // (1024**3))
                if "nvidia" in name or "geforce" in name or "rtx" in name or "gtx" in name:
                    info["vendor"] = "nvidia"
                elif "amd" in name or "radeon" in name:
                    info["vendor"] = "amd"
                elif "intel" in name or "iris" in name or "arc" in name:
                    info["vendor"] = "intel"
                info["device_name"] = gpu.get("Name", info["device_name"])
                info["driver_version"] = gpu.get("DriverVersion", info["driver_version"])
                info["compute_capability"] = gpu.get("VideoProcessor", info["compute_capability"])
            return info
        except Exception:
            pass

    return info


def _detect_linux() -> dict[str, Any]:
    info = {"vendor": "unknown", "device_name": "", "vram_gb": 0, "driver_version": "", "compute_capability": ""}

    # NVIDIA
    out = _run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version,compute_cap", "--format=json"])
    if out:
        try:
            data = json.loads(out)
            gpu = data["gpu"][0]
            info.update({
                "vendor": "nvidia",
                "device_name": gpu["name"],
                "vram_gb": int(gpu["memory.total"].split()[0]) // 1024,
                "driver_version": gpu["driver_version"],
                "compute_capability": gpu["compute_cap"],
            })
            return info
        except Exception:
            pass

    # AMD
    out = _run(["rocm-smi", "--showproductname", "--showmeminfo", "vram", "--showdriverversion", "--json"])
    if out:
        try:
            data = json.loads(out)
            gpu = data[list(data.keys())[0]]
            info.update({
                "vendor": "amd",
                "device_name": gpu.get("Product Name", ""),
                "vram_gb": int(gpu.get("VRAM Total Memory (B)", "0")) // (1024**3),
                "driver_version": gpu.get("Driver Version", ""),
            })
            return info
        except Exception:
            pass

    # Intel / generic
    out = _run(["lspci", "-nn"])
    if "VGA" in out:
        for line in out.splitlines():
            if "VGA" in line:
                info["device_name"] = line.split(":")[-1].strip()
                if "nvidia" in line.lower():
                    info["vendor"] = "nvidia"
                elif "amd" in line.lower() or "radeon" in line.lower():
                    info["vendor"] = "amd"
                elif "intel" in line.lower():
                    info["vendor"] = "intel"
                break
    return info


def _detect_macos() -> dict[str, Any]:
    info = {"vendor": "apple", "device_name": "", "vram_gb": 0, "driver_version": "", "compute_capability": ""}
    out = _run(["system_profiler", "SPDisplaysDataType", "-json"])
    if out:
        try:
            data = json.loads(out)
            for disp in data.get("SPDisplaysDataType", []):
                info["device_name"] = disp.get("sppci_model", "")
                vram = disp.get("sppci_vram", "0 MB")
                if "GB" in vram:
                    info["vram_gb"] = int(vram.split()[0])
                elif "MB" in vram:
                    info["vram_gb"] = max(1, int(vram.split()[0]) // 1024)
                break
        except Exception:
            pass
    return info


def detect_gpu() -> dict[str, Any]:
    """Main detection entry point."""
    system = platform.system().lower()
    if system == "windows":
        info = _detect_windows()
    elif system == "linux":
        info = _detect_linux()
    elif system == "darwin":
        info = _detect_macos()
    else:
        info = {"vendor": "unknown", "device_name": "", "vram_gb": 0, "driver_version": "", "compute_capability": ""}

    # Determine backend & defaults
    vendor = info["vendor"]
    vram = info["vram_gb"]

    if vendor == "nvidia":
        backend = "cuda"
        flags = ["-fa", "-ctk q8_0", "-ctv q8_0"]
    elif vendor == "amd":
        backend = "rocm"
        flags = ["--hip"]
    elif vendor == "apple":
        backend = "metal"
        flags = ["-mmv"]
    elif vendor == "intel":
        backend = "vulkan"
        flags = []
    else:
        backend = "cpu"
        flags = []

    # Profile selection
    if vram >= 16:
        profile = "max"
    elif vram >= 8:
        profile = "high"
    elif vram >= 4:
        profile = "medium"
    else:
        profile = "low"

    profiles = {
        "low":    {"ctx": 4096,  "ngl": 20 if vendor != "cpu" else 0, "quant": "q4_k_m"},
        "medium": {"ctx": 8192,  "ngl": 50 if vendor != "cpu" else 0, "quant": "q4_k_m"},
        "high":   {"ctx": 16384, "ngl": 99 if vendor != "cpu" else 0, "quant": "q4_k_m"},
        "max":    {"ctx": 32768, "ngl": 99 if vendor != "cpu" else 0, "quant": "q8_0"},
    }
    p = profiles[profile]

    # TPS estimate (quick benchmark)
    tps_est = 10.0  # default fallback

    return {
        **info,
        "backend": backend,
        "ctx": p["ctx"],
        "ngl": p["ngl"],
        "quant": p["quant"],
        "tps_est": tps_est,
        "flags": flags,
        "profiles": profiles,
    }


def get_cached_or_detect() -> dict[str, Any]:
    """Read cache if fresh (< 24h), else detect and cache."""
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)

    if CACHE_PATH.exists():
        try:
            mtime = CACHE_PATH.stat().st_mtime
            if time.time() - mtime < 86400:  # 24h
                with open(CACHE_PATH, "r", encoding="utf-8") as f:
                    return json.load(f)
        except Exception:
            pass

    info = detect_gpu()
    try:
        with open(CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(info, f, indent=2)
    except Exception:
        pass
    return info


def apply_profile(info: dict[str, Any], profile: str) -> dict[str, Any]:
    """Override ctx/ngl/quant based on profile."""
    if profile == "auto":
        return info
    profiles = info.get("profiles", {})
    if profile in profiles:
        p = profiles[profile]
        info = {**info, "ctx": p["ctx"], "ngl": p["ngl"], "quant": p["quant"]}
    return info


def preprocess(file_path: Path, content: str, config: dict) -> str:
    """No preprocessing for GPU_DIAGNOSE — it's a meta-skill."""
    return content


def postprocess(model_output: str, config: dict) -> dict:
    """Parse model output as JSON."""
    try:
        return {"gpu_info": json.loads(model_output)}
    except json.JSONDecodeError:
        # Try to extract JSON from markdown code block
        import re
        match = re.search(r"```(?:json)?\n(.*?)\n```", model_output, re.DOTALL)
        if match:
            try:
                return {"gpu_info": json.loads(match.group(1))}
            except json.JSONDecodeError:
                pass
        return {"gpu_info": {}, "_raw": model_output}


def validate(model_output: str, config: dict) -> tuple[bool, str]:
    try:
        data = json.loads(model_output)
        required = ["vendor", "ctx", "ngl", "quant", "backend"]
        for key in required:
            if key not in data:
                return False, f"Missing required field: {key}"
        return True, ""
    except json.JSONDecodeError as e:
        return False, f"Invalid JSON: {e}"


if __name__ == "__main__":
    # CLI test
    info = get_cached_or_detect()
    print(json.dumps(info, indent=2))