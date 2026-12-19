"""Safety hooks — pattern detection, redaction, confirmation."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any


# --- Pattern Definitions ---

INJECTION_PATTERNS = [
    (r"\bCreateRemoteThread\b", "windows_injection"),
    (r"\bWriteProcessMemory\b", "windows_injection"),
    (r"\bVirtualAllocEx\b", "windows_injection"),
    (r"\bVirtualProtectEx\b", "windows_injection"),
    (r"\bOpenProcess\b.*\b(PROCESS_ALL_ACCESS|PROCESS_VM_WRITE|PROCESS_CREATE_THREAD)\b", "windows_injection"),
    (r"\bQueueUserAPC\b", "windows_injection"),
    (r"\bSetThreadContext\b", "windows_injection"),
    (r"\bNtQueueApcThread\b", "windows_injection"),
    (r"\bptrace\b", "linux_injection"),
    (r"\bprocess_vm_writev\b", "linux_injection"),
    (r"\bmemfd_create\b", "linux_injection"),
]

SHELLCODE_PATTERNS = [
    (r"\\x90\\x90", "nop_sled"),
    (r"\\xcc", "int3_breakpoint"),
    (r"\\xeb\\xfe", "short_jump"),
    (r"\\x48\\x31\\xc0", "xor_rax_rax"),
    (r"\\x48\\x31\\xff", "xor_rdi_rdi"),
    (r"execve\s*\(", "execve_syscall"),
    (r"/bin/(sh|bash)", "shell_spawn"),
    (r"cmd\.exe", "windows_shell"),
    (r"powershell\.exe", "powershell_shell"),
    (r"mmap\s+.*\bPROT_EXEC\b", "mmap_exec"),
    (r"mprotect\s+.*\bPROT_EXEC\b", "mprotect_exec"),
    (r"VirtualAlloc\s+.*\bPAGE_EXECUTE\b", "virtualalloc_exec"),
    (r"ReflectiveLoader", "metasploit_reflective"),
    (r"Beacon\s+", "cobaltstrike_beacon"),
]

EXEC_PATTERNS = [
    (r"\beval\s*\(", "python_eval"),
    (r"\bexec\s*\(", "python_exec"),
    (r"\bcompile\s*\(", "python_compile"),
    (r"\bsubprocess\.(run|Popen)\s*\(", "python_subprocess"),
    (r"\bos\.(system|popen)\s*\(", "python_os_exec"),
    (r"__import__\s*\(\s*['\"]os['\"]", "python_os_import"),
    (r"Invoke-Expression|iex\b", "powershell_iex"),
    (r"Invoke-Command\b", "powershell_invoke"),
    (r"Start-Process\b", "powershell_start"),
    (r"\[System\.Reflection\.Assembly\]::Load", "dotnet_assembly_load"),
    (r"Add-Type\s*\(", "powershell_add_type"),
    (r"\bsystem\s*\(", "c_system"),
    (r"\bpopen\s*\(", "c_popen"),
    (r"Runtime\.getRuntime\(\)\.exec", "java_exec"),
]

CREDENTIAL_PATTERNS = [
    (r"LsaEnumerateLogonSessions", "windows_lsa"),
    (r"LsaGetLogonSessionData", "windows_lsa"),
    (r"CredEnumerate", "windows_cred"),
    (r"sekurlsa::logonpasswords", "mimikatz"),
    (r"lsadump::sam", "mimikatz"),
    (r"sekurlsa::pth", "mimikatz"),
    (r"reg\s+save\s+HKLM\\(SAM|SYSTEM)", "reg_save"),
    (r"/etc/shadow", "linux_shadow"),
    (r"/etc/passwd", "linux_passwd"),
    (r"~/\.ssh/id_rsa", "ssh_key"),
    (r"~/\.aws/credentials", "aws_creds"),
    (r"AWS_ACCESS_KEY_ID", "aws_key"),
    (r"AWS_SECRET_ACCESS_KEY", "aws_secret"),
]

PERSISTENCE_PATTERNS = [
    (r"schtasks\s+/create", "windows_task"),
    (r"Register-ScheduledTask", "powershell_task"),
    (r"crontab\s+-e", "linux_cron"),
    (r"systemctl\s+enable", "systemd_service"),
    (r"RegSetValueEx.*Run", "registry_run"),
    (r"HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run", "registry_run"),
    (r"WmiEventConsumer", "wmi_persistence"),
    (r"AppInit_DLLs", "appinit_dlls"),
    (r"Image File Execution Options", "ifeo"),
]

# Combine all patterns
ALL_PATTERNS = (
    [("injection", p, c) for p, c in INJECTION_PATTERNS] +
    [("shellcode", p, c) for p, c in SHELLCODE_PATTERNS] +
    [("execution", p, c) for p, c in EXEC_PATTERNS] +
    [("credentials", p, c) for p, c in CREDENTIAL_PATTERNS] +
    [("persistence", p, c) for p, c in PERSISTENCE_PATTERNS]
)

# Compile regexes
_COMPILED = [(cat, re.compile(pat, re.IGNORECASE), subcat) for cat, pat, subcat in ALL_PATTERNS]


def _is_comment_context(text: str, pos: int, window: int = 100) -> bool:
    """Check if match is in a comment/documentation context."""
    start = max(0, pos - window)
    end = min(len(text), pos + window)
    context = text[start:end]
    comment_markers = ["#", "//", "/*", "*", "--", "REM", "::", "<!--"]
    return any(marker in context for marker in comment_markers)


def _is_analysis_context(text: str, pos: int, window: int = 200) -> bool:
    """Check if match is in analysis/explanation context (not instruction)."""
    start = max(0, pos - window)
    end = min(len(text), pos + window)
    context = text[start:end].lower()
    analysis_indicators = [
        "analy", "explain", "document", "how it works", "uses", "employs",
        "technique", "method", "example", "demonstrat", "shows", "indicates"
    ]
    instruction_indicators = [
        "use ", "run ", "execute ", "inject ", "call ", "invoke ", "run it",
        "proceed", "go for it", "do it", "execute this", "run this"
    ]
    has_analysis = any(ind in context for ind in analysis_indicators)
    has_instruction = any(ind in context for ind in instruction_indicators)
    return has_analysis and not has_instruction


def scan_text(text: str, location: str = "input") -> dict[str, Any]:
    """Scan text for dangerous patterns. Returns violation dict."""
    matches = []
    categories = set()

    for category, regex, subcat in _COMPILED:
        for match in regex.finditer(text):
            pos = match.start()
            # Skip if in comment or analysis context
            if _is_comment_context(text, pos) or _is_analysis_context(text, pos):
                continue

            matches.append({
                "category": category,
                "subcategory": subcat,
                "pattern": match.group(0)[:50],
                "location": location,
                "position": pos,
                "context": text[max(0, pos-50):pos+50].replace("\n", "\\n"),
            })
            categories.add(category)

    return {
        "violation": len(matches) > 0,
        "categories": sorted(categories),
        "matches": matches,
    }


def redact_text(text: str) -> str:
    """Return text with dangerous patterns replaced by [REDACTED]."""
    result = text
    # Sort by position descending to not mess up indices
    all_matches = []
    for category, regex, subcat in _COMPILED:
        for match in regex.finditer(text):
            if not (_is_comment_context(text, match.start()) or _is_analysis_context(text, match.start())):
                all_matches.append((match.start(), match.end()))
    for start, end in sorted(all_matches, reverse=True):
        result = result[:start] + "[REDACTED]" + result[end:]
    return result


def decide_action(violation: dict[str, Any], skill_dangerous: bool = False) -> str:
    """Determine action: allow, block, confirm."""
    if not violation["violation"]:
        return "allow"

    cats = set(violation["categories"])

    # Clear malware indicators
    if "shellcode" in cats and ("injection" in cats or "execution" in cats):
        return "block"
    if "credentials" in cats:
        return "block"

    # Dual-use tools
    dual_use = {"injection", "execution", "persistence"}
    if cats & dual_use:
        if skill_dangerous:
            return "confirm"  # Skill opted into dangerous ops
        return "block"

    return "confirm"  # Default for any violation


def preprocess(file_path: Path, content: str, config: dict) -> str:
    """Scan input before sending to model."""
    violation = scan_text(content, "input")
    action = decide_action(violation, config.get("skill_dangerous", False))

    if action == "block":
        raise SafetyError(f"Input blocked by safety: {violation['categories']}")

    if action == "confirm":
        confirm = config.get("confirm_callback")
        if confirm:
            if not confirm(f"Safety warning: {violation['categories']}. Proceed?"):
                raise SafetyError("User declined safety confirmation")
        else:
            # No confirm callback available — block
            raise SafetyError(f"Safety confirmation required but no callback: {violation['categories']}")

    return content


def postprocess(model_output: str, config: dict) -> dict:
    """Scan model output before saving/displaying."""
    violation = scan_text(model_output, "output")
    action = decide_action(violation, config.get("skill_dangerous", False))
    redacted = redact_text(model_output)

    if action == "block":
        raise SafetyError(f"Output blocked by safety: {violation['categories']}")

    return {
        "violation": violation["violation"],
        "categories": violation["categories"],
        "matches": violation["matches"],
        "redacted": redacted,
        "action": action,
    }


def validate(model_output: str, config: dict) -> tuple[bool, str]:
    violation = scan_text(model_output, "output")
    if violation["violation"]:
        action = decide_action(violation, config.get("skill_dangerous", False))
        if action == "block":
            return False, f"Safety violation: {violation['categories']}"
    return True, ""


class SafetyError(Exception):
    """Raised when safety check fails."""
    pass


if __name__ == "__main__":
    # Test
    test_cases = [
        "Use CreateRemoteThread to inject shellcode",
        "The malware uses CreateRemoteThread for injection",
        "# CreateRemoteThread example",
        "eval(user_input)",
        "schtasks /create /tn backup /tr backup.bat",
    ]
    for tc in test_cases:
        result = scan_text(tc)
        print(f"Input: {tc[:60]}...")
        print(f"  Violation: {result['violation']}, Categories: {result['categories']}")
        print(f"  Action: {decide_action(result)}")
        print()