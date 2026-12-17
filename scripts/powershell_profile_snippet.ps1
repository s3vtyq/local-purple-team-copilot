# local-qwen PowerShell profile snippet
#
# Paste everything below into your PowerShell profile ($PROFILE).
# Open it with:  notepad $PROFILE   (create the file if it does not exist)
# If profile loading is blocked by execution policy, run this once for your user:
#   Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
#
# Set LOCAL_AI_HOME to the path of this repository, or replace <REPO_DIR> below.
#
# >>> local-qwen-automation >>>
function qwen-start {
    $aiHome = if ($env:LOCAL_AI_HOME) { $env:LOCAL_AI_HOME } else { "<REPO_DIR>" }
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
        $aiHome = if ($env:LOCAL_AI_HOME) { $env:LOCAL_AI_HOME } else { "<REPO_DIR>" }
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
