# 봇 상시 실행 런처
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
. "$PSScriptRoot\common.ps1"
Import-DotEnv "$root\.env"
Set-Location $root

$py = Join-Path $root '.venv\Scripts\python.exe'
$logDir = Join-Path $root 'data\logs'
$stateDir = Join-Path $root 'data\state'
New-Item -ItemType Directory -Force -Path $logDir, $stateDir | Out-Null
$log = Join-Path $logDir 'bot.log'
$pidFile = Join-Path $stateDir 'run_bot.pid'
$maxLog = if ($env:LOG_MAX_BYTES) { [long]$env:LOG_MAX_BYTES } else { 5242880 }

if (Test-Path $pidFile) {
    $oldPid = Get-Content $pidFile -ErrorAction SilentlyContinue
    if ($oldPid -and (Get-Process -Id $oldPid -ErrorAction SilentlyContinue)) {
        "run_bot.ps1이 이미 실행 중입니다(PID $oldPid)." | Out-File -Append -Encoding UTF8 $log
        exit 0
    }
}
$PID | Out-File $pidFile -Encoding ASCII -Force

try {
    while ($true) {
        Rotate-Log $log $maxLog 10
        "[$(Get-Date -f 'yyyy-MM-dd HH:mm:ss')] run_bot: app.py 시작" | Out-File -Append -Encoding UTF8 $log
        & $py app.py *>> $log
        "[$(Get-Date -f 'yyyy-MM-dd HH:mm:ss')] run_bot: app.py 종료(exit $LASTEXITCODE) → 10초 후 재시작" | Out-File -Append -Encoding UTF8 $log
        Start-Sleep 10
    }
} finally {
    Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
}
