param(
    [string]$ServerExe = $env:LLAMA_SERVER_EXE,
    [string]$ModelPath = $env:LOCAL_MODEL_PATH,
    [int]$ContextSize = 16384,
    [int]$Port = 8080,
    [string]$Device = "",
    [string]$WatcherScript = (Join-Path $PSScriptRoot "qwen_auto.py"),
    [switch]$OpenOutputs
)

# Starts a local llama-server (127.0.0.1 only) if it is not already answering,
# then runs the inbox watcher. No binaries or model weights are bundled.

if ([string]::IsNullOrWhiteSpace($ServerExe)) {
    $cmd = Get-Command llama-server -ErrorAction SilentlyContinue
    if ($cmd) { $ServerExe = $cmd.Source }
}
if ([string]::IsNullOrWhiteSpace($ServerExe)) {
    Write-Error "llama-server executable not found. Pass -ServerExe <path> or set LLAMA_SERVER_EXE (install llama.cpp via WinGet or upstream releases)."
    exit 1
}

if ([string]::IsNullOrWhiteSpace($ModelPath) -or -not (Test-Path -LiteralPath $ModelPath -PathType Leaf)) {
    Write-Error "Model file not found. Pass -ModelPath <path-to-model.gguf> or set LOCAL_MODEL_PATH."
    exit 1
}

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    Write-Error "python was not found on PATH. Install Python 3 and reopen PowerShell."
    exit 1
}

$serverArgs = "-m `"$ModelPath`" --host 127.0.0.1 --port $Port -ngl 99 --parallel 1 -c $ContextSize -fa on -ctk q8_0 -ctv q8_0"
if (-not [string]::IsNullOrWhiteSpace($Device)) {
    $serverArgs += " --device `"$Device`""
}

function Test-LocalServer {
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/v1/models" -UseBasicParsing -TimeoutSec 2
        return ($r.StatusCode -eq 200)
    } catch {
        return $false
    }
}

if (-not (Test-LocalServer)) {
    Write-Host "Starting llama-server on 127.0.0.1:$Port ..."
    Start-Process -FilePath $ServerExe -ArgumentList $serverArgs -WindowStyle Minimized
    $ready = $false
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Seconds 1
        if (Test-LocalServer) { $ready = $true; break }
    }
    if (-not $ready) {
        Write-Error "llama-server did not answer on 127.0.0.1:$Port within 60s."
        exit 1
    }
}

Write-Host "Server ready. Starting inbox watcher..."
# Pass the chosen port through so -Port stays in sync with the watcher.
$watcherArgs = @(
    $WatcherScript,
    "--watch",
    "--notify",
    "--url", "http://127.0.0.1:$Port/v1/chat/completions"
)
if ($OpenOutputs) { $watcherArgs += "--open" }
python @watcherArgs
