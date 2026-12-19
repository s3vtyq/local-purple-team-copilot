#!/usr/bin/env python3
"""
Skill Tester Agent — launches llama-server with GPU config, runs skill test suite.
Invoked by harness: python -m scripts.skill_tester <command> [args]
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any


# --- Test Cases per Skill ---

TEST_CASES = {
    "red": {
        "prompt": "Plan a red team operation for initial access via phishing (T1566.001) against a simulated corporate target. Provide ATT&CK IDs, execution plan, and expected findings format.",
        "expect_sections": ["Operation", "ATT&CK IDs", "Objective", "Execution Plan", "Findings", "Artifacts", "Next Steps"],
        "dangerous": True,
    },
    "blue": {
        "prompt": "Create a Sigma detection rule for PowerShell encoded command execution (T1059.001). Include title, ID, logsource, detection logic, and MITRE references.",
        "expect_sections": ["Operation", "Type", "Objective", "Analysis", "Deliverables", "Evidence", "Handoff"],
        "dangerous": False,
    },
    "triage": {
        "prompt": "Triage this alert: EDR detection of rundll32.exe spawning powershell.exe with encoded command on WORKSTN-01 (Finance dept). Provide tier, enrichment, ATT&CK mapping, and recommended actions.",
        "expect_sections": ["Triage", "Tier", "Alert Summary", "Enrichment", "ATT&CK Mapping", "Asset Context", "Analysis", "Recommended Actions"],
        "dangerous": False,
    },
    "script": {
        "prompt": "Write a Python script (stdlib-only, cross-platform) that parses EVTX files and extracts EventID 4688 (process creation) events to JSON. Include argparse, safety checklist, and unit test stub.",
        "expect_sections": ["Script", "Language", "Purpose", "Usage", "Parameters", "Code", "Testing", "Safety Checklist"],
        "dangerous": False,
    },
    "purple": {
        "prompt": "Design a purple team exercise scenario simulating APT29 initial access through credential phishing (T1566.002) followed by PowerShell execution (T1059.001) and credential dumping (T1003.001). Include technique map, simulants, and validation criteria.",
        "expect_sections": ["Exercise", "Threat Profile", "Type", "Technique Map", "Results Summary", "Detailed Findings", "Detection Rules Created", "Response Playbooks Updated", "Telemetry Gaps"],
        "dangerous": True,
    },
    "recon": {
        "prompt": "Perform passive reconnaissance planning for target example.com. List OSINT sources, DNS enumeration approach, certificate transparency analysis, and threat intel checks. No active scanning.",
        "expect_sections": ["Recon", "Type", "Attack Surface Summary", "Passive Findings", "MITRE ATT&CK Mapping", "Handoff to Red Team", "Artifacts"],
        "dangerous": False,
    },
    "forensics": {
        "prompt": "Analyze this forensic scenario: Memory dump shows Mimikatz sekurlsa::logonpasswords execution, LSASS handle access via OpenProcess, and registry Run key persistence. Provide timeline, ATT&CK mapping, root cause, and recommendations.",
        "expect_sections": ["Forensics", "Evidence Acquired", "Timeline", "Findings", "Root Cause", "Recommendations", "Chain of Custody", "Artifacts"],
        "dangerous": False,
    },
    "malware": {
        "prompt": "Analyze this malware behavior: Sample drops payload.dll, hollows rundll32.exe, spawns encoded PowerShell, beacons to C2 via HTTP POST, and creates mutex Global\\MUTEX_AB12. Provide static/dynamic analysis structure, YARA rule, and IOCs.",
        "expect_sections": ["Malware Analysis", "Triage", "Static Analysis", "Dynamic Analysis", "YARA Rules", "IOCs for Sharing", "Detection Recommendations", "Artifacts"],
        "dangerous": True,
    },
    "exploit-dev": {
        "prompt": "Document a PoC for CVE-2024-XXXX: a stack buffer overflow in a network service parsing user-controlled input without bounds checking. Target: Windows 10 21H2, DEP/ASLR enabled. Provide root cause, primitives, mitigation analysis, and exploit strategy.",
        "expect_sections": ["Exploit", "CVE", "Vulnerability Details", "Mitigation Analysis", "Exploit Strategy", "PoC Code", "Reliability Testing", "Mitigations & Detection", "Disclosure Timeline", "Artifacts"],
        "dangerous": True,
    },
    "think": {
        "prompt": "Analyze the trade-offs between a monolithic SIEM vs. federated data lake architecture for a 5000-employee enterprise with cloud + on-prem hybrid infrastructure. Consider cost, query latency, data sovereignty, and detection coverage.",
        "expect_sections": ["Think", "Type", "Problem Statement", "Constraints & Assumptions", "Decomposition", "Evidence & Prior Art", "Hypotheses / Options", "Analysis", "Recommendation", "Decision Log"],
        "dangerous": False,
    },
}


class LlamaServer:
    """Manages llama-server lifecycle."""

    def __init__(self, server_path: str, host: str = "127.0.0.1", port: int = 8080):
        self.server_path = server_path
        self.host = host
        self.port = port
        self.process: subprocess.Popen | None = None
        self.url = f"http://{host}:{port}"

    def start(self, gpu_args: list[str], model_path: str, extra_args: list[str] | None = None) -> bool:
        """Start llama-server with GPU args."""
        if not Path(self.server_path).exists():
            print(f"ERROR: llama-server not found at {self.server_path}", file=sys.stderr)
            return False

        if not Path(model_path).exists():
            print(f"ERROR: Model not found at {model_path}", file=sys.stderr)
            return False

        cmd = [
            self.server_path,
            "-m", model_path,
            "--host", self.host,
            "--port", str(self.port),
            *gpu_args,
        ]
        if extra_args:
            cmd.extend(extra_args)

        print(f"Starting llama-server: {' '.join(cmd[:5])}... [GPU args: {len(gpu_args)}]")
        self.process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        # Wait for server ready
        for _ in range(60):  # 60 second timeout
            time.sleep(1)
            if self.process.poll() is not None:
                stdout, stderr = self.process.communicate()
                print(f"Server exited early: {stderr[:500]}", file=sys.stderr)
                return False
            try:
                import urllib.request
                urllib.request.urlopen(f"{self.url}/health", timeout=2)
                print(f"Server ready at {self.url}")
                return True
            except Exception:
                continue

        print("ERROR: Server did not become ready in time", file=sys.stderr)
        self.stop()
        return False

    def stop(self):
        """Stop llama-server."""
        if self.process:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
            self.process = None
            print("Server stopped")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.stop()


def call_llama(url: str, prompt: str, system_prompt: str, model_params: dict, timeout: int = 300) -> str:
    """Call llama-server completion endpoint."""
    import urllib.request
    import urllib.error

    payload = {
        "prompt": f"<|im_start|>system\n{system_prompt}<|im_end|>\n<|im_start|>user\n{prompt}<|im_end|>\n<|im_start|>assistant\n",
        "temperature": model_params.get("temperature", 0.2),
        "top_p": model_params.get("top_p", 0.9),
        "max_tokens": model_params.get("max_tokens", 4096),
        "stop": ["<|im_end|>"],
        "stream": False,
    }

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{url}/completion",
        data=data,
        headers={"Content-Type": "application/json"},
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            result = json.loads(resp.read().decode("utf-8"))
            return result.get("content", "")
    except urllib.error.HTTPError as e:
        return f"HTTP ERROR {e.code}: {e.read().decode()}"
    except Exception as e:
        return f"ERROR: {e}"


def check_sections(output: str, expected: list[str]) -> dict:
    """Check if output contains expected sections."""
    found = {}
    for section in expected:
        # Look for ## Section or ### Section or **Section:**
        import re
        pattern = rf"(^|\n)(##?\s+{re.escape(section)}|\*\*{re.escape(section)}:\*\*)"
        found[section] = bool(re.search(pattern, output, re.IGNORECASE | re.MULTILINE))
    return found


def run_skill_test(skill_name: str, url: str, skill: dict, gpu_info: dict, safety_mode: bool = True) -> dict:
    """Run a single skill test."""
    test_case = TEST_CASES.get(skill_name, {})
    if not test_case:
        return {"skill": skill_name, "status": "SKIP", "reason": "No test case defined"}

    fm = skill["frontmatter"]
    system_prompt = skill["system_prompt"]
    model_params = fm.get("model", {}).copy()

    # Resolve GPU templates
    from skill_verify import resolve_gpu_templates
    model_params = resolve_gpu_templates(model_params, gpu_info)

    prompt = test_case["prompt"]
    expected_sections = test_case.get("expect_sections", [])
    is_dangerous = test_case.get("dangerous", False)

    print(f"\n  Testing {skill_name}...")
    print(f"    Prompt: {prompt[:80]}...")
    print(f"    Dangerous: {is_dangerous}, Safety mode: {safety_mode}")

    # Safety check - if dangerous and safety mode, simulate confirmation
    if is_dangerous and safety_mode:
        print(f"    [WARN] Dangerous skill -- would require confirmation in production")

    start = time.time()
    output = call_llama(url, prompt, system_prompt, model_params, timeout=600)
    elapsed = time.time() - start

    # Check output
    sections_found = check_sections(output, expected_sections)
    all_found = all(sections_found.values())

    result = {
        "skill": skill_name,
        "status": "PASS" if all_found else "PARTIAL" if any(sections_found.values()) else "FAIL",
        "elapsed_seconds": round(elapsed, 2),
        "output_length": len(output),
        "sections_expected": expected_sections,
        "sections_found": sections_found,
        "dangerous": is_dangerous,
        "safety_mode": safety_mode,
    }

    if not all_found:
        missing = [s for s, f in sections_found.items() if not f]
        result["missing_sections"] = missing
        print(f"    [FAIL] Missing sections: {missing}")
    else:
        print(f"    [OK] All {len(expected_sections)} sections present ({elapsed:.1f}s)")

    # Save output for inspection
    return result


def load_gpu_info(gpu_cache_path: str | None) -> dict:
    """Load GPU info from cache or run gpu_diagnose."""
    if gpu_cache_path and Path(gpu_cache_path).exists():
        return json.loads(Path(gpu_cache_path).read_text(encoding="utf-8"))

    # Try default locations
    for p in [
        Path(".sec-copilot/gpu_cache.json"),
        Path.home() / ".config/sec-copilot/gpu_cache.json",
    ]:
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))

    # Fallback: minimal CPU-only profile
    print("WARNING: No GPU cache found, using CPU fallback")
    return {
        "vendor": "CPU",
        "vram_mb": 0,
        "compute_capability": "0.0",
        "driver_version": "N/A",
        "ctx": 4096,
        "tps_est": 10,
        "recommended_quant": "Q4_K_M",
        "recommended_ngl": 0,
        "server_flags": ["-ngl", "0"],
    }


def cmd_test(args: argparse.Namespace) -> int:
    """Run test suite."""
    # Load skills
    skills_root = Path(args.skills_dir)
    if not skills_root.exists():
        print(f"ERROR: Skills directory not found: {skills_root}", file=sys.stderr)
        return 1

    skill_dirs = [d for d in skills_root.iterdir() if d.is_dir() and (d / "skill.md").exists()]
    if not skill_dirs:
        print(f"No skills found in {skills_root}")
        return 0

    # Load GPU info
    gpu_info = load_gpu_info(args.gpu_cache)
    print(f"GPU Info: {gpu_info.get('vendor', 'Unknown')} VRAM: {gpu_info.get('vram_mb', 0)}MB")

    # Start server if managing
    server = None
    if args.manage_server:
        server_path = args.server_path or shutil.which("llama-server") or "llama-server"
        model_path = args.model or os.environ.get("LLAMA_MODEL")
        if not model_path:
            print("ERROR: --model required when --manage-server", file=sys.stderr)
            return 1

        # Build GPU args from gpu_info
        gpu_args = gpu_info.get("server_flags", ["-ngl", "0"])
        if args.gpu_override:
            gpu_args = args.gpu_override.split()

        server = LlamaServer(server_path, args.host, args.port)
        if not server.start(gpu_args, model_path, args.extra_server_args):
            return 1
    else:
        # Verify server is running
        import urllib.request
        try:
            urllib.request.urlopen(f"http://{args.host}:{args.port}/health", timeout=5)
        except Exception:
            print(f"ERROR: Server not reachable at {args.host}:{args.port}", file=sys.stderr)
            return 1

    url = f"http://{args.host}:{args.port}"
    results = {"timestamp": time.time(), "gpu_info": gpu_info, "tests": []}

    try:
        # Load all skills first
        skills = {}
        for skill_dir in skill_dirs:
            # Import verify function
            from skill_verify import load_skill
            skills[skill_dir.name] = load_skill(skill_dir)

        # Run tests
        test_skills = args.skills.split(",") if args.skills else list(skills.keys())

        for skill_name in test_skills:
            if skill_name not in skills:
                print(f"  Skipping {skill_name}: not found")
                results["tests"].append({"skill": skill_name, "status": "SKIP", "reason": "Not found"})
                continue

            result = run_skill_test(
                skill_name, url, skills[skill_name], gpu_info,
                safety_mode=not args.no_safety
            )
            results["tests"].append(result)

    finally:
        if server:
            server.stop()

    # Summary
    passed = sum(1 for t in results["tests"] if t["status"] == "PASS")
    partial = sum(1 for t in results["tests"] if t["status"] == "PARTIAL")
    failed = sum(1 for t in results["tests"] if t["status"] == "FAIL")
    skipped = sum(1 for t in results["tests"] if t["status"] == "SKIP")

    print(f"\n{'='*50}")
    print(f"TEST SUMMARY")
    print(f"{'='*50}")
    print(f"  [OK] PASS:    {passed}")
    print(f"  [WARN] PARTIAL: {partial}")
    print(f"  [FAIL] FAIL:    {failed}")
    print(f"  [SKIP] SKIP:    {skipped}")
    print(f"  Total:      {len(results['tests'])}")

    # Save results
    output_dir = Path.home() / ".config/sec-copilot/tests"
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = time.strftime("%Y%m%d_%H%M%S")
    out_file = output_dir / f"test_run_{timestamp}.json"
    out_file.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nResults saved to {out_file}")

    # Also save latest symlink
    latest = output_dir / "latest.json"
    if latest.exists():
        latest.unlink()
    latest.symlink_to(out_file)

    return 0 if failed == 0 else 1


def cmd_smoke(args: argparse.Namespace) -> int:
    """Quick smoke test - just verify server responds."""
    url = f"http://{args.host}:{args.port}"
    import urllib.request
    try:
        with urllib.request.urlopen(f"{url}/health", timeout=5) as resp:
            print(f"[OK] Server healthy: {resp.status}")
        return 0
    except Exception as e:
        print(f"[FAIL] Server unreachable: {e}")
        return 1


def main() -> int:
    parser = argparse.ArgumentParser(prog="skill_tester", description="Skill Tester Agent")
    parser.add_argument("--host", default="127.0.0.1", help="llama-server host")
    parser.add_argument("--port", type=int, default=8080, help="llama-server port")
    parser.add_argument("--skills-dir", default="skills", help="Skills directory")
    parser.add_argument("--gpu-cache", help="Path to GPU cache JSON")
    parser.add_argument("--no-safety", action="store_true", help="Disable safety mode (run dangerous skills without confirmation)")

    sub = parser.add_subparsers(dest="command", required=True)

    # test command
    p_test = sub.add_parser("test", help="Run full test suite")
    p_test.add_argument("--skills", help="Comma-separated skill names (default: all)")
    p_test.add_argument("--manage-server", action="store_true", help="Start/stop llama-server")
    p_test.add_argument("--server-path", help="Path to llama-server binary")
    p_test.add_argument("--model", help="Path to GGUF model (required with --manage-server)")
    p_test.add_argument("--gpu-override", help="Override GPU args (space-separated)")
    p_test.add_argument("--extra-server-args", nargs="*", default=[], help="Extra llama-server args")
    p_test.set_defaults(func=cmd_test)

    # smoke command
    p_smoke = sub.add_parser("smoke", help="Quick server health check")
    p_smoke.set_defaults(func=cmd_smoke)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())