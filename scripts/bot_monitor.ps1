# 봇 상태 모니터 — 봇/ollama/워치독/인덱스를 콘솔에 실시간 표시(눈으로 확인용).
# 추가로, 핵심 실행기(run_bot/워치독)가 없으면 자동으로 띄운다(부팅 시 자동시작 누락 대비).
# 이 창은 닫아도 봇은 계속 돈다. 시작프로그램 bot_monitor.vbs 가 보이는 창으로 띄운다.
chcp 65001 > $null
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$Host.UI.RawUI.WindowTitle = "봇 상태 모니터 (닫아도 봇은 계속 동작)"
$root = Split-Path -Parent $PSScriptRoot
. "$PSScriptRoot\common.ps1"
Import-DotEnv "$root\.env"
$py = "$root\.venv\Scripts\python.exe"
$hostUrl = if ($env:OLLAMA_HOST) { $env:OLLAMA_HOST.TrimEnd('/') } else { 'http://localhost:11434' }
$embedModel = if ($env:OLLAMA_EMBED_MODEL) { $env:OLLAMA_EMBED_MODEL } else { 'bge-m3' }

# 콘솔 QuickEdit(클릭 시 멈춤) 비활성화 — 창을 클릭해도 화면 갱신이 멈추지 않게 한다.
try {
    $sig = @'
[DllImport("kernel32.dll", SetLastError=true)] public static extern IntPtr GetStdHandle(int n);
[DllImport("kernel32.dll", SetLastError=true)] public static extern bool GetConsoleMode(IntPtr h, out uint m);
[DllImport("kernel32.dll", SetLastError=true)] public static extern bool SetConsoleMode(IntPtr h, uint m);
'@
    $k = Add-Type -MemberDefinition $sig -Name CM -Namespace W -PassThru
    $h = $k::GetStdHandle(-10)   # STD_INPUT_HANDLE
    $m = 0
    [void]$k::GetConsoleMode($h, [ref]$m)
    $m = ($m -band (-bnot 0x0040)) -bor 0x0080   # ENABLE_QUICK_EDIT 끄고 ENABLE_EXTENDED_FLAGS 켜기
    [void]$k::SetConsoleMode($h, $m)
} catch {}

function Count-Proc($name, $needle) {
    @(Get-CimInstance Win32_Process -Filter "Name='$name'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -like "*$needle*" }).Count
}
function Start-Hidden($file) {
    Start-Process "powershell.exe" -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$root\scripts\$file`"" -WindowStyle Hidden
}

# 질의응답 한 줄을 창 폭에 맞춰 직접 줄바꿈한다. 이어지는 줄도 들여쓰기를 유지(한글=2칸 폭).
function Write-QaLine([string]$line) {
    $width = [Math]::Max(40, $Host.UI.RawUI.BufferSize.Width - 1)
    $pre = "   "          # 첫 줄 들여쓰기
    $max = $width - $pre.Length
    $sb = ""; $w = 0
    foreach ($ch in $line.ToCharArray()) {
        $n = [int]$ch
        $cw = if (($n -ge 0x1100 -and $n -le 0x115F) -or ($n -ge 0x2E80 -and $n -le 0xA4CF) -or
                  ($n -ge 0xAC00 -and $n -le 0xD7A3) -or ($n -ge 0xF900 -and $n -le 0xFAFF) -or
                  ($n -ge 0xFF00 -and $n -le 0xFF60)) { 2 } else { 1 }
        if ($w + $cw -gt $max) {
            Write-Host "$pre$sb" -ForegroundColor Gray
            $pre = "       "   # 이어지는 줄은 더 깊게 들여쓰기
            $max = $width - $pre.Length
            $sb = ""; $w = 0
        }
        $sb += $ch; $w += $cw
    }
    if ($sb) { Write-Host "$pre$sb" -ForegroundColor Gray }
}

# 부팅 시 다른 .vbs(run_bot/워치독)가 먼저 뜰 시간을 준다(자가복구 중복 기동 방지)
Start-Sleep 10
$chunks = "?"
$lastChunkCheck = (Get-Date).AddMinutes(-10)

while ($true) {
    $bot = Count-Proc "python.exe" "$root*app.py"
    $rb  = Count-Proc "powershell.exe" "run_bot"
    $wd  = Count-Proc "powershell.exe" "ollama_watchdog"

    # 자가복구 — 실행기가 없으면 띄운다
    $recovered = ""
    if ($rb -eq 0) { Start-Hidden "run_bot.ps1"; $recovered += " run_bot 기동" }
    if ($wd -eq 0) { Start-Hidden "ollama_watchdog.ps1"; $recovered += " 워치독 기동" }

    # ollama
    $ollamaOk = $false; $models = ""
    try {
        $t = Invoke-RestMethod "$hostUrl/api/tags" -TimeoutSec 4
        $models = ($t.models | ForEach-Object { $_.name }) -join ', '
        $ollamaOk = @($t.models | Where-Object { $_.name -like "$embedModel*" }).Count -gt 0
    } catch {}

    # 인덱스 청크수는 무거우니 2분에 한 번만 갱신
    if (((Get-Date) - $lastChunkCheck).TotalSeconds -gt 120) {
        try { $chunks = (& $py -X utf8 -c "from src.rag.vectorstore import VectorStore; print(VectorStore().count())" 2>$null).Trim() } catch { $chunks = "?" }
        $lastChunkCheck = Get-Date
    }

    Clear-Host
    Write-Host "==================== 봇 상태 ====================" -ForegroundColor Cyan
    Write-Host " 이 창은 '확인용'입니다. 닫아도 봇은 계속 돕니다. (5초 갱신)`n" -ForegroundColor DarkGray

    if ($bot -gt 0) { Write-Host "   봇 (app.py)    : [정상] 가동 중" -ForegroundColor Green }
    else            { Write-Host "   봇 (app.py)    : [중단] 꺼져 있음 (런처가 곧 재시작)" -ForegroundColor Red }

    if ($rb -gt 0)  { Write-Host "   봇 런처        : [정상] run_bot 가동 (꺼지면 봇 자동 재시작)" -ForegroundColor Green }
    else            { Write-Host "   봇 런처        : [복구중] run_bot 띄우는 중..." -ForegroundColor Yellow }

    if ($ollamaOk)  { Write-Host "   ollama         : [정상] $models" -ForegroundColor Green }
    else            { Write-Host "   ollama         : [문제] 모델 미인식/응답없음 (워치독이 복구)" -ForegroundColor Red }

    if ($wd -gt 0)  { Write-Host "   ollama 워치독  : [정상] 가동 (ollama 죽으면 자동 복구)" -ForegroundColor Green }
    else            { Write-Host "   ollama 워치독  : [복구중] 워치독 띄우는 중..." -ForegroundColor Yellow }

    Write-Host "   인덱스 청크    : $chunks 개" -ForegroundColor Gray
    if ($recovered) { Write-Host "   * 자가복구:$recovered" -ForegroundColor Magenta }

    # 최근 질의응답 (누가 무엇을 묻고 어떻게 답했는지)
    Write-Host "`n   ----- 최근 질의응답 (마지막 6건) -----" -ForegroundColor Cyan
    $qalog = "$root\data\logs\qa.log"
    if (Test-Path $qalog) {
        $lines = @(Get-Content $qalog -Encoding UTF8 -Tail 6)
        if ($lines.Count -gt 0) { $lines | ForEach-Object { Write-QaLine $_ } }
        else { Write-Host "   (아직 질문이 없습니다)" -ForegroundColor DarkGray }
    }
    else { Write-Host "   (아직 질문이 없습니다)" -ForegroundColor DarkGray }

    Write-Host "`n   갱신: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')" -ForegroundColor DarkGray

    $allOk = ($bot -gt 0) -and ($rb -gt 0) -and $ollamaOk
    if ($allOk) { Write-Host "`n   => 전체 정상. 봇이 슬랙에서 응답할 수 있습니다." -ForegroundColor Green }
    else        { Write-Host "`n   => 점검/복구 중. 잠시 후 [정상]으로 바뀌는지 보세요." -ForegroundColor Yellow }

    Start-Sleep 5
}
