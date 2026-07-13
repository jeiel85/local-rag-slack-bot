# Ollama 임베딩 모델 워치독
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
. "$PSScriptRoot\common.ps1"
Import-DotEnv "$root\.env"
if ($env:OLLAMA_MODELS_DIR) { $env:OLLAMA_MODELS = $env:OLLAMA_MODELS_DIR }
if (-not $env:OLLAMA_KEEP_ALIVE) { $env:OLLAMA_KEEP_ALIVE = '24h' }

$hostUrl = if ($env:OLLAMA_HOST) { $env:OLLAMA_HOST.TrimEnd('/') } else { 'http://localhost:11434' }
$embedModel = if ($env:OLLAMA_EMBED_MODEL) { $env:OLLAMA_EMBED_MODEL } else { 'bge-m3' }
$logDir = Join-Path $root 'data\logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir 'ollama_watchdog.log'
$maxLog = if ($env:LOG_MAX_BYTES) { [long]$env:LOG_MAX_BYTES } else { 5242880 }
function Log($m) { Rotate-Log $log $maxLog 10; "[$(Get-Date -f 'yyyy-MM-dd HH:mm:ss')] $m" | Out-File $log -Append -Encoding UTF8 }

function Test-ModelOk {
    try {
        $tags = Invoke-RestMethod "$hostUrl/api/tags" -TimeoutSec 5
        return (@($tags.models | Where-Object { $_.name -like "$embedModel*" })).Count -gt 0
    } catch { return $false }
}

Log "=== Ollama 워치독 시작: $embedModel ==="
while ($true) {
    if (-not (Test-ModelOk)) {
        Log "'$embedModel' 미인식 → Ollama 재기동"
        Get-Process -Name 'ollama app', 'ollama' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
        Start-Sleep 2
        Start-Process -FilePath 'ollama' -ArgumentList 'serve' -WindowStyle Hidden
        for ($i = 0; $i -lt 40; $i++) { Start-Sleep 1; if (Test-ModelOk) { break } }
        if (Test-ModelOk) { Log '재기동 성공' } else { Log '재기동 후에도 미인식' }
    }
    Start-Sleep 30
}
