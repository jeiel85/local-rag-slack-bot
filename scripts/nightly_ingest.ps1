# Windows 작업 스케줄러용 야간 재구축
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
. "$PSScriptRoot\common.ps1"
Import-DotEnv "$root\.env"
Set-Location $root

$logDir = Join-Path $root 'data\logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir 'nightly_ingest.log'
$maxLog = if ($env:LOG_MAX_BYTES) { [long]$env:LOG_MAX_BYTES } else { 5242880 }
Rotate-Log $log $maxLog 10
function Log($m) { "[$(Get-Date -f 'yyyy-MM-dd HH:mm:ss')] $m" | Out-File $log -Append -Encoding UTF8 }

$py = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) { Log "Python 가상환경 없음: $py"; exit 2 }

Log '=== nightly ingest 시작 ==='
$hostUrl = if ($env:OLLAMA_HOST) { $env:OLLAMA_HOST.TrimEnd('/') } else { 'http://localhost:11434' }
$embedModel = if ($env:OLLAMA_EMBED_MODEL) { $env:OLLAMA_EMBED_MODEL } else { 'bge-m3' }
if ($env:OLLAMA_MODELS_DIR) { $env:OLLAMA_MODELS = $env:OLLAMA_MODELS_DIR }
if (-not $env:OLLAMA_KEEP_ALIVE) { $env:OLLAMA_KEEP_ALIVE = '24h' }

function Test-OllamaModel {
    try {
        $tags = Invoke-RestMethod "$hostUrl/api/tags" -TimeoutSec 5
        return (@($tags.models | Where-Object { $_.name -like "$embedModel*" })).Count -gt 0
    } catch { return $false }
}

if (-not (Test-OllamaModel)) {
    Log "Ollama 모델 '$embedModel' 미인식 → serve 재기동"
    Get-Process -Name 'ollama app', 'ollama' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep 2
    Start-Process 'ollama' -ArgumentList 'serve' -WindowStyle Hidden
    for ($i = 0; $i -lt 40; $i++) { Start-Sleep 1; if (Test-OllamaModel) { break } }
}
if (-not (Test-OllamaModel)) { Log 'Ollama 준비 실패 — 중단'; exit 1 }
Log "Ollama 모델 인식: $embedModel"

# Slack 증분 추출. .env를 현재 프로세스에 로드했으므로 SLACK_CHANNEL_ID가 정상 반영된다.
if ($env:SLACK_CHANNEL_ID) {
    $exportLog = Join-Path $logDir 'slack_export.log'
    Rotate-Log $exportLog $maxLog 10
    Log "Slack 증분 추출 시작: $env:SLACK_CHANNEL_ID"
    & $py "$root\scripts\export_slack.py" $env:SLACK_CHANNEL_ID --incremental *>> $exportLog
    if ($LASTEXITCODE -eq 0) { Log 'Slack 증분 추출 완료/변경 없음' }
    else { Log "Slack 추출 실패(exit $LASTEXITCODE) — 기존 추출본으로 재구축 계속" }
}

$rebuildLog = Join-Path $logDir 'nightly_rebuild_out.log'
Rotate-Log $rebuildLog $maxLog 10
Log '버전형 인덱스 재구축 시작'
& $py "$root\scripts\nightly_rebuild.py" *>> $rebuildLog
$rc = $LASTEXITCODE
Log "nightly_rebuild 종료(exit $rc)"
if ($rc -eq 0) {
    Log '활성 포인터 교체 성공 — 봇은 다음 질의부터 새 인덱스를 자동 사용'
} else {
    Log '재구축 미적용 — 기존 활성 인덱스 유지'
}
Log '=== nightly ingest 끝 ==='
exit $rc
