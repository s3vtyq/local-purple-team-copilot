#!/usr/bin/env python3
"""
Skill Creator Agent — generates skill.md + hooks.py from templates or natural language.
Invoked by harness: python -m scripts.skill_creator <command> [args]
"""

from __future__ import annotations

import argparse
import json
import sys
import textwrap
from pathlib import Path
from typing import Any


# --- Templates ---

TEMPLATES = {
    "red": {
        "name": "red",
        "description": "Red team / offensive security operations",
        "tags": ["offensive", "exploitation", "initial-access", "lateral-movement", "privilege-escalation"],
        "model": {
            "temperature": 0.2,
            "top_p": 0.9,
            "max_tokens": 8192,
            "reasoning": {"enabled": True, "budget": 4096},
            "gpu_layers": -1,
            "context": 16384,
        },
        "tools": ["read", "write", "exec", "net"],
        "safety": {"dangerous": True, "confirm": True},
        "io": {"input": "stdin", "output": "file", "format": "markdown"},
        "routing": {"inbox_prefix": "red_", "directories": ["red"]},
        "system_prompt": """# Red Team Operations

You are an expert red team operator conducting authorized offensive security testing.

## Scope & Authorization
- All operations must be explicitly authorized
- Stay within scope — never exceed defined boundaries
- Document everything — every action, finding, and artifact
- No persistence without approval

## Methodology
Follow MITRE ATT&CK framework. Map all activities to tactics.

## Output Format
Every response MUST be valid Markdown with sections:
- ## Operation: <name>
- **ATT&CK IDs:** Txxxx, Tyyyy
- ### Objective
- ### Execution Plan
- ### Findings
- ### Artifacts
- ### Next Steps
""",
    },
    "blue": {
        "name": "blue",
        "description": "Blue team / defensive security operations",
        "tags": ["defensive", "detection", "response", "hunting", "hardening"],
        "model": {
            "temperature": 0.1,
            "top_p": 0.9,
            "max_tokens": 8192,
            "reasoning": {"enabled": True, "budget": 4096},
            "gpu_layers": -1,
            "context": 16384,
        },
        "tools": ["read", "write", "exec", "net"],
        "safety": {"dangerous": False, "confirm": False},
        "io": {"input": "stdin", "output": "file", "format": "markdown"},
        "routing": {"inbox_prefix": "blue_", "directories": ["blue"]},
        "system_prompt": """# Blue Team Operations

You are an expert blue team operator conducting defensive security operations.

## Output Format
Every response MUST be valid Markdown with sections:
- ## Operation: <name>
- **Type:** detection|hunt|response|harden
- ### Objective
- ### Analysis
- ### Deliverables (Sigma, KQL, YARA, Hardening)
- ### Evidence & Artifacts
- ### Handoff
""",
    },
    "triage": {
        "name": "triage",
        "description": "Alert triage & initial analysis",
        "tags": ["triage", "analysis", "prioritization", "enrichment"],
        "model": {
            "temperature": 0.1,
            "top_p": 0.9,
            "max_tokens": 4096,
            "reasoning": {"enabled": False},
            "gpu_layers": -1,
            "context": 8192,
        },
        "tools": ["read", "write", "exec", "net"],
        "safety": {"dangerous": False, "confirm": False},
        "io": {"input": "stdin", "output": "file", "format": "markdown"},
        "routing": {"inbox_prefix": "triage_", "directories": ["triage"]},
        "system_prompt": """# Triage Operations

You are a senior SOC analyst performing rapid alert triage.

## Output Format
- ## Triage: <alert_id>
- **Tier:** P1|P2|P3|P4|FP
- ### Alert Summary
- ### Enrichment (table)
- ### ATT&CK Mapping
- ### Asset Context
- ### Analysis
- ### Recommended Actions
- ### Handoff Package / FP Rationale
""",
    },
    "script": {
        "name": "script",
        "description": "Security automation & tooling",
        "tags": ["automation", "tooling", "scripting", "utility"],
        "model": {
            "temperature": 0.1,
            "top_p": 0.95,
            "max_tokens": 8192,
            "reasoning": {"enabled": False},
            "gpu_layers": -1,
            "context": 16384,
        },
        "tools": ["read", "write", "exec", "net"],
        "safety": {"dangerous": False, "confirm": False},
        "io": {"input": "stdin", "output": "file", "format": "markdown"},
        "routing": {"inbox_prefix": "script_", "directories": ["script"]},
        "system_prompt": """# Script Operations

You are a senior security engineer writing production-grade automation.

## Principles
- Stdlib-first, cross-platform, defensive coding, privacy-aware, modular

## Output Format
- ## Script: <name>
- **Language:** python|powershell|bash
- ### Purpose
- ### Usage
- ### Parameters (table)
- ### Code (complete, runnable)
- ### Testing
- ### Safety Checklist
""",
    },
    "purple": {
        "name": "purple",
        "description": "Purple team exercises — adversary emulation & detection validation",
        "tags": ["purple", "emulation", "validation", "exercise", "attack-simulation"],
        "model": {
            "temperature": 0.2,
            "top_p": 0.9,
            "max_tokens": 8192,
            "reasoning": {"enabled": True, "budget": 4096},
            "gpu_layers": -1,
            "context": 16384,
        },
        "tools": ["read", "write", "exec", "net"],
        "safety": {"dangerous": True, "confirm": True},
        "io": {"input": "stdin", "output": "file", "format": "markdown"},
        "routing": {"inbox_prefix": "purple_", "directories": ["purple"]},
        "system_prompt": """# Purple Team Operations

You are a purple team lead orchestrating adversary emulation exercises.

## Output Format
- ## Exercise: <name>
- **Threat Profile:** <APT group / ransomware / custom>
- ### Technique Map (table)
- ### Results Summary
- ### Detailed Findings
- ### Detection Rules Created
- ### Response Playbooks Updated
- ### Telemetry Gaps Identified
- ### Next Exercise
""",
    },
    "recon": {
        "name": "recon",
        "description": "Reconnaissance & intelligence gathering",
        "tags": ["recon", "osint", "enumeration", "footprinting", "intel"],
        "model": {
            "temperature": 0.2,
            "top_p": 0.9,
            "max_tokens": 8192,
            "reasoning": {"enabled": False},
            "gpu_layers": -1,
            "context": 16384,
        },
        "tools": ["read", "write", "exec", "net"],
        "safety": {"dangerous": False, "confirm": False},
        "io": {"input": "stdin", "output": "file", "format": "markdown"},
        "routing": {"inbox_prefix": "recon_", "directories": ["recon"]},
        "system_prompt": """# Recon Operations

You are an expert conducting authorized reconnaissance.

## Output Format
- ## Recon: <target>
- **Type:** passive|active|hybrid
- ### Attack Surface Summary
- ### Passive Findings (DNS, Certs, Threat Intel, Code Repos)
- ### Active Findings (Port Scan, Web Enum)
- ### MITRE ATT&CK Mapping
- ### Handoff to Red Team
- ### Artifacts
""",
    },
    "forensics": {
        "name": "forensics",
        "description": "Digital forensics & incident response (DFIR)",
        "tags": ["forensics", "dfir", "memory", "disk", "timeline", "evidence"],
        "model": {
            "temperature": 0.1,
            "top_p": 0.9,
            "max_tokens": 8192,
            "reasoning": {"enabled": False},
            "gpu_layers": -1,
            "context": 16384,
        },
        "tools": ["read", "write", "exec", "net"],
        "safety": {"dangerous": False, "confirm": False},
        "io": {"input": "stdin", "output": "file", "format": "markdown"},
        "routing": {"inbox_prefix": "forensics_", "directories": ["forensics"]},
        "system_prompt": """# Forensics Operations

You are a certified DFIR analyst.

## Output Format
- ## Forensics: <case_id>
- ### Evidence Acquired (table with hashes)
- ### Timeline (Key Events table)
- ### Findings (by ATT&CK tactic)
- ### Root Cause
- ### Recommendations
- ### Chain of Custody
- ### Artifacts
""",
    },
    "malware": {
        "name": "malware",
        "description": "Malware analysis — static, dynamic, behavioral",
        "tags": ["malware", "analysis", "reversing", "static", "dynamic", "yara"],
        "model": {
            "temperature": 0.1,
            "top_p": 0.9,
            "max_tokens": 8192,
            "reasoning": {"enabled": False},
            "gpu_layers": -1,
            "context": 16384,
        },
        "tools": ["read", "write", "exec", "net"],
        "safety": {"dangerous": True, "confirm": True},
        "io": {"input": "stdin", "output": "file", "format": "markdown"},
        "routing": {"inbox_prefix": "malware_", "directories": ["malware"]},
        "system_prompt": """# Malware Analysis Operations

You are a malware analyst conducting static, dynamic, and behavioral analysis.

## Safety First
- MUST confirm before any execution
- MUST use isolated environment

## Output Format
- ## Malware Analysis: <sample_id>
- ### Triage (hashes, file type, packer, VT, strings)
- ### Static Analysis (imports, strings/IOCs, capabilities table)
- ### Dynamic Analysis (process tree, file system, network)
- ### YARA Rules
- ### IOCs for Sharing (YAML)
- ### Detection Recommendations
- ### Attribution (Low Confidence)
- ### Artifacts
""",
    },
    "exploit-dev": {
        "name": "exploit-dev",
        "description": "Exploit development — vulnerability research, PoC, weaponization",
        "tags": ["exploit", "vulnerability", "poc", "weaponization", "reverse-engineering"],
        "model": {
            "temperature": 0.2,
            "top_p": 0.95,
            "max_tokens": 8192,
            "reasoning": {"enabled": True, "budget": 4096},
            "gpu_layers": -1,
            "context": 16384,
        },
        "tools": ["read", "write", "exec", "net"],
        "safety": {"dangerous": True, "confirm": True},
        "io": {"input": "stdin", "output": "file", "format": "markdown"},
        "routing": {"inbox_prefix": "exploit_", "directories": ["exploit-dev"]},
        "system_prompt": """# Exploit Development Operations

You are a vulnerability researcher developing PoC exploits for authorized testing.

## Safety & Ethics
- MUST confirm before any exploit execution
- MUST target only authorized systems
- Responsible disclosure — coordinate with vendor

## Output Format
- ## Exploit: <vuln_id>
- **CVE:** CVE-YYYY-NNNN or 0-day
- ### Vulnerability Details (Root Cause, Trigger, Primitives)
- ### Mitigation Analysis (table)
- ### Exploit Strategy (numbered steps)
- ### PoC Code (complete, runnable)
- ### Reliability Testing (table)
- ### Mitigations & Detection
- ### Disclosure Timeline
- ### Artifacts
""",
    },
    "think": {
        "name": "think",
        "description": "Deep reasoning & analysis — planning, architecture, research",
        "tags": ["reasoning", "planning", "architecture", "research", "analysis"],
        "model": {
            "temperature": 0.3,
            "top_p": 0.95,
            "max_tokens": 16384,
            "reasoning": {"enabled": True, "budget": 8192},
            "gpu_layers": -1,
            "context": 32768,
        },
        "tools": ["read", "write", "exec", "net"],
        "safety": {"dangerous": False, "confirm": False},
        "io": {"input": "stdin", "output": "file", "format": "markdown"},
        "routing": {"inbox_prefix": "think_", "directories": ["think"]},
        "system_prompt": """# Think Operations

You are a senior security architect and researcher performing deep reasoning.

## When to Use
- Architecture reviews, threat modeling
- Research, vulnerability analysis
- Planning, exercise design
- Complex analysis, decision support

## Output Format
- ## Think: <topic>
- **Type:** architecture|research|planning|analysis|decision
- ### Problem Statement
- ### Constraints & Assumptions (table)
- ### Decomposition
- ### Evidence & Prior Art
- ### Hypotheses / Options (table with scores)
- ### Analysis
- ### Recommendation
- ### Decision Log
""",
    },
}


HOOKS_TEMPLATE = '''"""Custom hooks for {name} skill — preprocess, postprocess, validate."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def preprocess(file_path: Path, content: str, config: dict) -> str:
    """Transform input before sending to model."""
    # Example: extract indicators, normalize format, truncate
    return content


def postprocess(model_output: str, config: dict) -> dict:
    """Transform model output before saving."""
    # Example: parse sections, validate format, extract structured data
    return {{
        "raw": model_output,
        "sections": {{}},  # parsed sections
    }}


def validate(model_output: str, config: dict) -> tuple[bool, str]:
    """Validate model output meets skill contract."""
    # Return (True, "") if valid, (False, "error message") if not
    return True, ""


if __name__ == "__main__":
    # Quick self-test
    test = "test input"
    print(preprocess(Path("test"), test, {{}}))
    print(postprocess("test output", {{}}))
    print(validate("test output", {{}}))
'''


def load_template(name: str) -> dict[str, Any]:
    """Load a built-in template."""
    if name not in TEMPLATES:
        raise ValueError(f"Unknown template: {name}. Available: {', '.join(TEMPLATES.keys())}")
    return TEMPLATES[name].copy()


def render_frontmatter(skill: dict[str, Any]) -> str:
    """Render skill dict as YAML frontmatter."""
    import yaml
    return "---\n" + yaml.dump(skill, sort_keys=False, default_flow_style=False).rstrip() + "\n---\n"


def render_skill_md(skill: dict[str, Any]) -> str:
    """Render complete skill.md content."""
    fm = skill.copy()
    system_prompt = fm.pop("system_prompt", "")
    frontmatter = render_frontmatter(fm)
    return frontmatter + "\n" + system_prompt.strip() + "\n"


def cmd_create(args: argparse.Namespace) -> int:
    """Create skill from template."""
    skill_dir = Path(args.output) / args.name
    skill_dir.mkdir(parents=True, exist_ok=True)

    if args.template:
        skill = load_template(args.template)
        skill["name"] = args.name
        if args.description:
            skill["description"] = args.description
    else:
        # Interactive / NL mode - minimal skeleton
        skill = {
            "name": args.name,
            "version": "1.0",
            "description": args.description or f"{args.name} skill",
            "tags": args.tags.split(",") if args.tags else [],
            "model": {
                "temperature": 0.2,
                "top_p": 0.9,
                "max_tokens": 8192,
                "reasoning": {"enabled": False},
                "gpu_layers": -1,
                "context": 16384,
            },
            "tools": ["read", "write"],
            "safety": {"dangerous": args.dangerous, "confirm": args.dangerous},
            "io": {"input": "stdin", "output": "file", "format": "markdown"},
            "routing": {"inbox_prefix": f"{args.name}_", "directories": [args.name]},
            "system_prompt": f"# {args.name.title()} Operations\n\nDescribe your skill here.\n",
        }

    # Write skill.md
    skill_md = render_skill_md(skill)
    (skill_dir / "skill.md").write_text(skill_md, encoding="utf-8")

    # Write hooks.py if requested
    if args.hooks or args.template:
        hooks_content = HOOKS_TEMPLATE.format(name=args.name)
        (skill_dir / "hooks.py").write_text(hooks_content, encoding="utf-8")

    print(f"Created skill: {skill_dir}")
    print(f"  - skill.md")
    if args.hooks or args.template:
        print(f"  - hooks.py")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    """List available templates."""
    print("Built-in templates:")
    for name, tpl in TEMPLATES.items():
        tags = ", ".join(tpl["tags"])
        dangerous = "[DANGEROUS]" if tpl["safety"]["dangerous"] else "[SAFE]"
        print(f"  {name:12} {dangerous} - {tpl['description']} [{tags}]")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    """Validate a skill directory."""
    skill_dir = Path(args.path)
    skill_md = skill_dir / "skill.md"
    hooks_py = skill_dir / "hooks.py"

    if not skill_md.exists():
        print(f"ERROR: {skill_md} not found", file=sys.stderr)
        return 1

    # Parse frontmatter
    content = skill_md.read_text(encoding="utf-8")
    if not content.startswith("---"):
        print("ERROR: Missing YAML frontmatter", file=sys.stderr)
        return 1

    try:
        import yaml
        parts = content.split("---", 2)
        frontmatter = yaml.safe_load(parts[1])
        system_prompt = parts[2].strip() if len(parts) > 2 else ""
    except Exception as e:
        print(f"ERROR: Invalid YAML: {e}", file=sys.stderr)
        return 1

    # Validate required fields
    required = ["name", "version", "description", "model", "tools", "safety", "io", "routing"]
    for field in required:
        if field not in frontmatter:
            print(f"ERROR: Missing required field: {field}", file=sys.stderr)
            return 1

    # Validate model subfields
    model_req = ["temperature", "top_p", "max_tokens", "reasoning", "gpu_layers", "context"]
    for field in model_req:
        if field not in frontmatter["model"]:
            print(f"ERROR: model.{field} missing", file=sys.stderr)
            return 1

    # Validate safety
    if "dangerous" not in frontmatter["safety"]:
        print("ERROR: safety.dangerous missing", file=sys.stderr)
        return 1

    # Validate routing
    if "inbox_prefix" not in frontmatter["routing"] or "directories" not in frontmatter["routing"]:
        print("ERROR: routing.inbox_prefix or routing.directories missing", file=sys.stderr)
        return 1

    # Validate hooks.py if exists
    if hooks_py.exists():
        try:
            compile(hooks_py.read_text(encoding="utf-8"), hooks_py, "exec")
        except SyntaxError as e:
            print(f"ERROR: hooks.py syntax error: {e}", file=sys.stderr)
            return 1
        # Check required functions
        hooks_content = hooks_py.read_text(encoding="utf-8")
        for func in ["preprocess", "postprocess", "validate"]:
            if f"def {func}" not in hooks_content:
                print(f"WARNING: hooks.py missing {func}()", file=sys.stderr)

    # Validate system prompt present
    if not system_prompt:
        print("WARNING: Empty system prompt", file=sys.stderr)

    print(f"OK: {skill_dir.name} — valid skill")
    print(f"  Name: {frontmatter['name']}")
    print(f"  Version: {frontmatter['version']}")
    print(f"  Dangerous: {frontmatter['safety']['dangerous']}")
    print(f"  Tools: {', '.join(frontmatter['tools'])}")
    print(f"  Routing: {frontmatter['routing']['inbox_prefix']} + {frontmatter['routing']['directories']}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="skill_creator", description="Skill Creator Agent")
    sub = parser.add_subparsers(dest="command", required=True)

    # create
    p_create = sub.add_parser("create", help="Create new skill from template")
    p_create.add_argument("name", help="Skill name (directory name)")
    p_create.add_argument("--template", choices=list(TEMPLATES.keys()), help="Built-in template to use")
    p_create.add_argument("--description", help="Skill description")
    p_create.add_argument("--tags", help="Comma-separated tags")
    p_create.add_argument("--dangerous", action="store_true", help="Mark as dangerous (requires confirmation)")
    p_create.add_argument("--hooks", action="store_true", help="Generate hooks.py skeleton")
    p_create.add_argument("--output", default="skills", help="Output directory (default: skills/)")
    p_create.set_defaults(func=cmd_create)

    # list
    p_list = sub.add_parser("list", help="List built-in templates")
    p_list.set_defaults(func=cmd_list)

    # validate
    p_validate = sub.add_parser("validate", help="Validate skill directory")
    p_validate.add_argument("path", help="Path to skill directory")
    p_validate.set_defaults(func=cmd_validate)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())