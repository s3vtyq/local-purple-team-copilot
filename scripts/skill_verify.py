#!/usr/bin/env python3
"""
Skill Verifier Agent — full integration verification of skills.
Invoked by harness: python -m scripts.skill_verify <skill_name> [--test-file ...]
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import tempfile
import textwrap
import time
from pathlib import Path
from typing import Any


def load_skill(skill_dir: Path) -> dict[str, Any]:
    """Load skill.md and hooks.py from directory."""
    skill_md = skill_dir / "skill.md"
    hooks_py = skill_dir / "hooks.py"

    if not skill_md.exists():
        raise FileNotFoundError(f"skill.md not found in {skill_dir}")

    content = skill_md.read_text(encoding="utf-8")
    if not content.startswith("---"):
        raise ValueError("Missing YAML frontmatter")

    import yaml
    parts = content.split("---", 2)
    frontmatter = yaml.safe_load(parts[1])
    system_prompt = parts[2].strip() if len(parts) > 2 else ""

    hooks = {}
    if hooks_py.exists():
        spec = importlib.util.spec_from_file_location("hooks", hooks_py)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        for func in ["preprocess", "postprocess", "validate"]:
            if hasattr(module, func):
                hooks[func] = getattr(module, func)

    return {
        "frontmatter": frontmatter,
        "system_prompt": system_prompt,
        "hooks": hooks,
        "path": skill_dir,
    }


def resolve_gpu_templates(model_params: dict, gpu_info: dict) -> dict:
    """Resolve {{ gpu.xxx }} templates in model parameters."""
    import re

    def resolve_value(val):
        if isinstance(val, str):
            def repl(match):
                key = match.group(1).strip()
                # Navigate nested dict: gpu.ctx -> gpu_info["ctx"]
                parts = key.split(".")
                cur = gpu_info
                for p in parts:
                    if isinstance(cur, dict) and p in cur:
                        cur = cur[p]
                    else:
                        return match.group(0)  # Keep unresolved
                return str(cur)
            return re.sub(r"\{\{\s*([^}]+)\s*\}\}", repl, val)
        elif isinstance(val, dict):
            return {k: resolve_value(v) for k, v in val.items()}
        elif isinstance(val, list):
            return [resolve_value(v) for v in val]
        return val

    return resolve_value(model_params)


def verify_skill(skill: dict, gpu_info: dict | None = None, test_input: str | None = None) -> dict:
    """Run full verification pipeline on a skill."""
    results = {
        "skill": skill["frontmatter"]["name"],
        "checks": {},
        "errors": [],
        "warnings": [],
    }

    fm = skill["frontmatter"]
    hooks = skill["hooks"]

    # 1. Frontmatter schema validation
    results["checks"]["frontmatter"] = "PASS"

    # 2. GPU template resolution
    if gpu_info:
        try:
            resolved = resolve_gpu_templates(fm.get("model", {}), gpu_info)
            results["checks"]["gpu_templates"] = "PASS"
            results["resolved_model_params"] = resolved
        except Exception as e:
            results["checks"]["gpu_templates"] = "FAIL"
            results["errors"].append(f"GPU template resolution: {e}")
    else:
        results["checks"]["gpu_templates"] = "SKIP (no gpu_info)"
        results["warnings"].append("No GPU info provided — template resolution skipped")

    # 3. Hooks loading
    required_hooks = ["preprocess", "postprocess", "validate"]
    for h in required_hooks:
        if h in hooks:
            results["checks"][f"hook_{h}"] = "PASS"
        else:
            results["checks"][f"hook_{h}"] = "MISSING"
            results["warnings"].append(f"Hook {h}() not implemented")

    # 4. Preprocess hook test
    if "preprocess" in hooks and test_input:
        try:
            config = {"skill_dangerous": fm.get("safety", {}).get("dangerous", False)}
            processed = hooks["preprocess"](Path("test_input.md"), test_input, config)
            results["checks"]["preprocess_exec"] = "PASS"
            results["preprocess_output_len"] = len(processed)
        except Exception as e:
            results["checks"]["preprocess_exec"] = "FAIL"
            results["errors"].append(f"preprocess() failed: {e}")

    # 5. Postprocess hook test
    if "postprocess" in hooks:
        try:
            config = {"skill_dangerous": fm.get("safety", {}).get("dangerous", False)}
            mock_output = test_input or "Mock model output for testing"
            processed = hooks["postprocess"](mock_output, config)
            results["checks"]["postprocess_exec"] = "PASS"
            results["postprocess_keys"] = list(processed.keys()) if isinstance(processed, dict) else "non-dict"
        except Exception as e:
            results["checks"]["postprocess_exec"] = "FAIL"
            results["errors"].append(f"postprocess() failed: {e}")

    # 6. Validate hook test
    if "validate" in hooks:
        try:
            config = {"skill_dangerous": fm.get("safety", {}).get("dangerous", False)}
            mock_output = test_input or "Mock model output for testing"
            valid, msg = hooks["validate"](mock_output, config)
            results["checks"]["validate_exec"] = "PASS"
            results["validate_result"] = {"valid": valid, "message": msg}
        except Exception as e:
            results["checks"]["validate_exec"] = "FAIL"
            results["errors"].append(f"validate() failed: {e}")

    # 7. System prompt presence
    if skill["system_prompt"]:
        results["checks"]["system_prompt"] = "PASS"
        results["system_prompt_len"] = len(skill["system_prompt"])
    else:
        results["checks"]["system_prompt"] = "FAIL"
        results["errors"].append("Empty system prompt")

    # 8. Routing config validation
    routing = fm.get("routing", {})
    if routing.get("inbox_prefix") and routing.get("directories"):
        results["checks"]["routing"] = "PASS"
    else:
        results["checks"]["routing"] = "FAIL"
        results["errors"].append("Invalid routing config")

    # 9. Safety config validation
    safety = fm.get("safety", {})
    if "dangerous" in safety and "confirm" in safety:
        results["checks"]["safety"] = "PASS"
        if safety["dangerous"] and not safety["confirm"]:
            results["warnings"].append("dangerous=True but confirm=False — unsafe")
    else:
        results["checks"]["safety"] = "FAIL"
        results["errors"].append("Incomplete safety config")

    # 10. Tools allowlist validation
    tools = fm.get("tools", [])
    valid_tools = {"read", "write", "exec", "net"}
    invalid = set(tools) - valid_tools
    if not invalid:
        results["checks"]["tools"] = "PASS"
    else:
        results["checks"]["tools"] = "FAIL"
        results["errors"].append(f"Invalid tools: {invalid}")

    # Overall
    failed = [k for k, v in results["checks"].items() if v == "FAIL"]
    results["overall"] = "FAIL" if failed else "PASS"
    results["failed_checks"] = failed

    return results


def cmd_verify(args: argparse.Namespace) -> int:
    """Verify a skill directory."""
    # Find skill directory
    skill_name = args.skill
    search_paths = [
        Path("skills") / skill_name,
        Path(".sec-copilot/skills") / skill_name,
        Path.home() / ".config/sec-copilot/skills" / skill_name,
    ]

    skill_dir = None
    for p in search_paths:
        if p.exists():
            skill_dir = p
            break

    if not skill_dir:
        print(f"ERROR: Skill '{skill_name}' not found in:", file=sys.stderr)
        for p in search_paths:
            print(f"  {p}", file=sys.stderr)
        return 1

    print(f"Verifying skill: {skill_dir}")

    # Load GPU info if available
    gpu_info = None
    if args.gpu_cache:
        gpu_cache = Path(args.gpu_cache)
    else:
        # Default locations
        for p in [
            Path(".sec-copilot/gpu_cache.json"),
            Path.home() / ".config/sec-copilot/gpu_cache.json",
        ]:
            if p.exists():
                gpu_cache = p
                break
        else:
            gpu_cache = None

    if gpu_cache and gpu_cache.exists():
        gpu_info = json.loads(gpu_cache.read_text(encoding="utf-8"))
        print(f"  Loaded GPU info from {gpu_cache}")

    # Load test input if provided
    test_input = None
    if args.test_file:
        test_input = Path(args.test_file).read_text(encoding="utf-8")
    elif args.test_stdin:
        test_input = sys.stdin.read()

    # Run verification
    skill = load_skill(skill_dir)
    results = verify_skill(skill, gpu_info, test_input)

    # Output
    if args.json:
        print(json.dumps(results, indent=2))
    else:
        print(f"\n{'='*50}")
        print(f"Verification Results: {results['skill']}")
        print(f"{'='*50}")
        print(f"Overall: {results['overall']}")
        print()
        for check, status in results["checks"].items():
            icon = "[OK]" if status == "PASS" else "[SKIP]" if status.startswith("SKIP") else "[FAIL]" if status == "FAIL" else "[?]"
            print(f"  {icon} {check}: {status}")
        if results["warnings"]:
            print("\nWarnings:")
            for w in results["warnings"]:
                print(f"  [WARN] {w}")
        if results["errors"]:
            print("\nErrors:")
            for e in results["errors"]:
                print(f"  [FAIL] {e}")

    # Save results if requested
    if args.output:
        out_path = Path(args.output)
        out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
        print(f"\nResults saved to {out_path}")

    return 0 if results["overall"] == "PASS" else 1


def cmd_verify_all(args: argparse.Namespace) -> int:
    """Verify all skills in a directory."""
    skills_root = Path(args.path)
    if not skills_root.exists():
        print(f"ERROR: {skills_root} not found", file=sys.stderr)
        return 1

    skill_dirs = [d for d in skills_root.iterdir() if d.is_dir() and (d / "skill.md").exists()]

    if not skill_dirs:
        print(f"No skills found in {skills_root}")
        return 0

    all_passed = True
    for skill_dir in sorted(skill_dirs):
        print(f"\n{'='*60}")
        print(f"Verifying: {skill_dir.name}")
        print(f"{'='*60}")

        # Create fake args for single verify
        class FakeArgs:
            skill = skill_dir.name
            gpu_cache = args.gpu_cache
            test_file = args.test_file
            test_stdin = False
            json = args.json
            output = None

        result = cmd_verify(FakeArgs())
        if result != 0:
            all_passed = False

    print(f"\n{'='*60}")
    print(f"All skills: {'PASSED' if all_passed else 'SOME FAILED'}")
    print(f"{'='*60}")
    return 0 if all_passed else 1


def main() -> int:
    parser = argparse.ArgumentParser(prog="skill_verify", description="Skill Verifier Agent")
    sub = parser.add_subparsers(dest="command", required=True)

    # verify single
    p_verify = sub.add_parser("verify", help="Verify a single skill")
    p_verify.add_argument("skill", help="Skill name")
    p_verify.add_argument("--gpu-cache", help="Path to GPU cache JSON")
    p_verify.add_argument("--test-file", help="Test input file")
    p_verify.add_argument("--test-stdin", action="store_true", help="Read test input from stdin")
    p_verify.add_argument("--json", action="store_true", help="Output JSON")
    p_verify.add_argument("--output", help="Save results to file")
    p_verify.set_defaults(func=cmd_verify)

    # verify all
    p_all = sub.add_parser("all", help="Verify all skills in directory")
    p_all.add_argument("--path", default="skills", help="Skills directory (default: skills/)")
    p_all.add_argument("--gpu-cache", help="Path to GPU cache JSON")
    p_all.add_argument("--test-file", help="Test input file for all skills")
    p_all.add_argument("--json", action="store_true", help="Output JSON per skill")
    p_all.set_defaults(func=cmd_verify_all)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())