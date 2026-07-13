# 일일 질의응답 품질 리포트
$root = Split-Path -Parent $PSScriptRoot
. "$PSScriptRoot\common.ps1"
Import-DotEnv "$root\.env"
Set-Location $root
$logDir = Join-Path $root 'data\logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir 'qa_report.log'
$maxLog = if ($env:LOG_MAX_BYTES) { [long]$env:LOG_MAX_BYTES } else { 5242880 }
Rotate-Log $log $maxLog 10
& "$root\.venv\Scripts\python.exe" "$root\scripts\qa_daily_report.py" *>> $log
exit $LASTEXITCODE
