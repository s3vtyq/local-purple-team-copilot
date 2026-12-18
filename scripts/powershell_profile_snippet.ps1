# local-qwen PowerShell profile snippet
#
# 1. Copy this whole file into your PowerShell profile:
#      notepad $PROFILE        (create the file if it does not exist)
# 2. Edit $LocalQwenRepo below so it points at the folder where you cloned this repo.
#    (Or set the environment variable LOCAL_AI_HOME and leave the line as-is.)
# 3. If profiles are blocked, run this once for your user account:
#      Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
#
# >>> local-qwen-automation >>>
# EDIT THIS: full path to the folder where you cloned this repo.
$LocalQwenRepo = "C:\path\to\your\local-purple-team-copilot"

function qwen-start {
    $aiHome = if ($env:LOCAL_AI_HOME) { $env:LOCAL_AI_HOME } else { $LocalQwenRepo }
    powershell -ExecutionPolicy Bypass -File (Join-Path $aiHome "scripts\start-all.ps1")
}

function qwen {
    [CmdletBinding()]
    param(
        [Parameter(Position = 0)][string]$Prompt,
        [string]$File,
        [ValidateSet("purple", "red", "blue", "script", "triage")][string]$Mode = "purple",
        [switch]$Think,
        [switch]$Open,
        [switch]$Clip,
        [Parameter(ValueFromPipeline = $true, DontShow = $true)][string]$InputObject
    )
    begin {
        $buf = New-Object System.Collections.Generic.List[string]
    }
    process {
        if ($null -ne $InputObject) { $buf.Add($InputObject) }
    }
    end {
        $aiHome = if ($env:LOCAL_AI_HOME) { $env:LOCAL_AI_HOME } else { $LocalQwenRepo }
        $argList = @((Join-Path $aiHome "scripts\qwen_auto.py"))
        $argList += @("--mode", $Mode)
        if ($Think)  { $argList += "--think" }
        if ($Open)   { $argList += "--open" }
        if ($File)   { $argList += @("--file", $File) }
        if ($Prompt) { $argList += @("--prompt", $Prompt) }

        if ($Clip) {
            $clipText = Get-Clipboard -Raw
            if ([string]::IsNullOrWhiteSpace($clipText)) {
                Write-Warning "Clipboard is empty."
                return
            }
            $argList += "--stdin"
            $clipText | python @argList
            return
        }
        if ($buf.Count -gt 0) {
            $argList += "--stdin"
            ($buf -join "`n") | python @argList
            return
        }
        python @argList
    }
}
# <<< local-qwen-automation <<<
