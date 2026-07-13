<# 수동 상태 점검 #>
$proj = Split-Path -Parent $PSScriptRoot
. "$PSScriptRoot\common.ps1"
Import-DotEnv "$proj\.env"
Set-Location $proj
$py = Join-Path $proj '.venv\Scripts\python.exe'
$hostUrl = if ($env:OLLAMA_HOST) { $env:OLLAMA_HOST.TrimEnd('/') } else { 'http://localhost:11434' }
$embedModel = if ($env:OLLAMA_EMBED_MODEL) { $env:OLLAMA_EMBED_MODEL } else { 'bge-m3' }

Write-Host '=== 봇 상태 점검 ===' -ForegroundColor Cyan

$bot = Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like "*$proj*app.py*" }
if ($bot) { Write-Host ("[OK] 봇 실행 중 (PID {0})" -f ($bot.ProcessId -join ', ')) -ForegroundColor Green }
else { Write-Host '[DOWN] 이 프로젝트의 app.py 프로세스가 없습니다.' -ForegroundColor Red }

try {
    $tags = Invoke-RestMethod "$hostUrl/api/tags" -TimeoutSec 5
    $found = @($tags.models | Where-Object { $_.name -like "$embedModel*" }).Count -gt 0
    if ($found) { Write-Host "[OK] Ollama 임베딩 모델 인식: $embedModel" -ForegroundColor Green }
    else { Write-Host "[WARN] Ollama는 응답하지만 '$embedModel' 모델이 없습니다." -ForegroundColor Yellow }
} catch {
    Write-Host "[DOWN] Ollama 무응답: $hostUrl" -ForegroundColor Red
}

if (Test-Path $py) {
    $idx = & $py -X utf8 -c "from src.rag.vectorstore import VectorStore; s=VectorStore(); print(str(s.count())+'|'+s.collection.name)" 2>$null
    if ($LASTEXITCODE -eq 0 -and $idx) {
        $parts = $idx -split '\|', 2
        Write-Host ("[OK] 활성 인덱스: {0} 청크 / {1}" -f $parts[0], $parts[1]) -ForegroundColor Green
    } else { Write-Host '[WARN] 활성 인덱스 조회 실패' -ForegroundColor Yellow }
} else { Write-Host "[DOWN] 가상환경 Python 없음: $py" -ForegroundColor Red }

$manifest = Join-Path $proj 'data\chroma\active_index.json'
if (Test-Path $manifest) {
    try {
        $m = Get-Content $manifest -Raw -Encoding UTF8 | ConvertFrom-Json
        Write-Host ("[INFO] 마지막 활성화: {0} / probe={1}" -f $m.activated_at, $m.validation.probe_status) -ForegroundColor Gray
    } catch {}
}

$log = Join-Path $proj 'data\logs\bot.log'
if (Test-Path $log) {
    Write-Host "`n--- bot.log 마지막 4줄 ---" -ForegroundColor DarkGray
    Get-Content $log -Tail 4 -Encoding UTF8
}
