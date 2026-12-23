# Bật / tắt web OCEAN trên Windows. Chạy qua chay-web.bat và tat-web.bat ở thư mục gốc.
# Backend và cloudflared chạy ngầm, nên đóng cửa sổ hay bấm Ctrl+C ở đây không làm chết link.
param([switch]$Stop)

$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root 'backend'
$Frontend = Join-Path $Root 'frontend'
$Port = 8000
$Local = "http://localhost:$Port"
$LogDir = Join-Path ([IO.Path]::GetTempPath()) 'ocean-web'
$BackendLog = Join-Path $LogDir 'backend.log'
$TunnelLog = Join-Path $LogDir 'cloudflared.log'
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch { }
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$ProgressPreference = 'SilentlyContinue'

function Step($t) { Write-Host "`n$t" -ForegroundColor Cyan }
function Good($t) { Write-Host "  $t" -ForegroundColor Green }
function Bad($t) { Write-Host "  $t" -ForegroundColor Yellow }

function Stop-Tree($id) { cmd /c "taskkill /PID $id /T /F >nul 2>nul" }

function Stop-Tunnel {
    Get-CimInstance Win32_Process |
        Where-Object { $_.Name -like 'cloudflared*' -and $_.CommandLine -like "*localhost:$Port*" } |
        ForEach-Object { Stop-Tree $_.ProcessId }
}

# Chỉ tắt đúng backend của web này, không đụng tới chương trình khác
function Stop-Backend {
    Get-CimInstance Win32_Process |
        Where-Object { ($_.Name -like 'python*' -or $_.Name -like 'uvicorn*') -and $_.CommandLine -like '*app.main:app*' } |
        ForEach-Object { Stop-Tree $_.ProcessId }
    Start-Sleep -Seconds 1
    foreach ($id in (Get-PortOwner)) {
        $p = Get-Process -Id $id -ErrorAction SilentlyContinue
        if ($p -and $p.ProcessName -like 'python*') { Stop-Tree $id }
    }
}

function Get-PortOwner {
    @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty OwningProcess -Unique)
}

function Test-Local {
    try { (Invoke-WebRequest "$Local/api/health" -UseBasicParsing -TimeoutSec 5).StatusCode -eq 200 } catch { $false }
}

# Hỏi địa chỉ qua HTTPS để không phụ thuộc DNS của nhà mạng, và để Windows không nhớ nhầm "không tìm thấy"
function Get-PublicIp($name) {
    foreach ($url in "https://1.1.1.1/dns-query?name=$name&type=A", "https://dns.google/resolve?name=$name&type=A") {
        try {
            $c = (Invoke-WebRequest $url -Headers @{ Accept = 'application/dns-json' } -UseBasicParsing -TimeoutSec 8).Content
            if ($c -is [byte[]]) { $c = [Text.Encoding]::UTF8.GetString($c) }
            $a = @(($c | ConvertFrom-Json).Answer | Where-Object { $_.type -eq 1 })
            if ($a.Count) { return $a[0].data }
        } catch { }
    }
    return $null
}

function Test-Link($name) {
    $ip = Get-PublicIp $name
    if (-not $ip) { return $false }
    $code = & curl.exe -s -o NUL -m 10 -w '%{http_code}' --resolve "${name}:443:$ip" "https://$name/api/health"
    return $code -eq '200'
}

function Find-Cloudflared {
    $c = Get-Command cloudflared -ErrorAction SilentlyContinue
    if ($c) { return $c.Source }
    foreach ($d in ${env:ProgramFiles(x86)}, $env:ProgramFiles) {
        if ($d -and (Test-Path "$d\cloudflared\cloudflared.exe")) { return "$d\cloudflared\cloudflared.exe" }
    }
    return $null
}

# Trả về tên miền đã kiểm tra là mở được, hoặc $null
function Start-Tunnel($exe, $protocol) {
    Stop-Tunnel
    Start-Sleep -Seconds 1
    Remove-Item $TunnelLog -ErrorAction SilentlyContinue
    Start-Process -FilePath $exe -ArgumentList "tunnel --protocol $protocol --url $Local" -WindowStyle Hidden `
        -RedirectStandardError $TunnelLog -RedirectStandardOutput "$TunnelLog.out"
    $name = $null
    $end = (Get-Date).AddSeconds(120)
    while ((Get-Date) -lt $end) {
        Start-Sleep -Seconds 4
        Write-Host '.' -NoNewline
        $text = Get-Content $TunnelLog -Raw -ErrorAction SilentlyContinue
        if (-not $name -and $text -match 'https://([a-z0-9]+(?:-[a-z0-9]+)+\.trycloudflare\.com)') { $name = $Matches[1] }
        if ($name -and $text -match 'Registered tunnel connection' -and (Test-Link $name)) {
            Write-Host ''
            return $name
        }
    }
    Write-Host ''
    return $null
}

# ---------------------------------------------------------------- tắt web
if ($Stop) {
    Stop-Tunnel
    Stop-Backend
    Good 'Đã tắt web và link Internet.'
    exit 0
}

# ---------------------------------------------------------------- bật web
New-Item -ItemType Directory -Force $LogDir | Out-Null
$python = Join-Path $Backend '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    Bad 'Chưa thấy backend\.venv. Hãy cài đặt theo README.md trước.'
    exit 1
}

Step '1/3  Chuẩn bị giao diện'
$index = Join-Path $Frontend 'dist\index.html'
$sources = @(Get-ChildItem (Join-Path $Frontend 'src'), (Join-Path $Frontend 'public') -Recurse -File) + @(Get-Item (Join-Path $Frontend 'index.html'))
$newest = $sources | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not (Test-Path $index) -or $newest.LastWriteTime -gt (Get-Item $index).LastWriteTime) {
    Push-Location $Frontend
    if (-not (Test-Path 'node_modules')) { & npm.cmd install }
    & npm.cmd run build
    $ok = $LASTEXITCODE -eq 0
    Pop-Location
    if (-not $ok) { Bad 'Build giao diện bị lỗi. Chụp màn hình này gửi để được hỗ trợ.'; exit 1 }
}
Good 'Xong.'

Step '2/3  Bật web trên máy này'
Stop-Backend
$owner = Get-PortOwner
if ($owner.Count) {
    Bad "Cổng $Port đang bị chương trình khác dùng (mã $($owner -join ', ')). Hãy tắt chương trình đó rồi chạy lại."
    exit 1
}
$env:PYTHONUTF8 = '1'
$app = Start-Process -FilePath $python -ArgumentList "-m uvicorn app.main:app --port $Port" -WorkingDirectory $Backend `
    -WindowStyle Hidden -RedirectStandardError $BackendLog -RedirectStandardOutput "$BackendLog.out" -PassThru
$end = (Get-Date).AddSeconds(120)
while (-not (Test-Local)) {
    if ($app.HasExited -or (Get-Date) -gt $end) {
        Bad 'Backend không bật được. Nội dung lỗi:'
        Get-Content $BackendLog -Tail 25 -Encoding UTF8 -ErrorAction SilentlyContinue
        exit 1
    }
    Start-Sleep -Seconds 1
}
Good "Web đã chạy: $Local"
Start-Process $Local

Step '3/3  Lấy link Internet (có thể mất vài phút)'
$exe = Find-Cloudflared
if (-not $exe) {
    Bad 'Chưa cài cloudflared nên chưa có link cho người khác. Cài bằng lệnh:'
    Write-Host '  winget install --id Cloudflare.cloudflared'
    exit 0
}
$name = $null
foreach ($protocol in 'auto', 'http2', 'auto') {
    $name = Start-Tunnel $exe $protocol
    if ($name) { break }
    Bad 'Link này không hoạt động, đang lấy link khác...'
}
if (-not $name) {
    Stop-Tunnel
    Bad "Cloudflare chưa cấp được link chạy được. Web trên máy này vẫn dùng tốt: $Local"
    Get-Content $TunnelLog -Tail 8 -ErrorAction SilentlyContinue
    exit 1
}

$link = "https://$name"
try { Set-Clipboard $link } catch { }
Write-Host "`n  LINK CỦA BẠN (đã kiểm tra, mở được):" -ForegroundColor Green
Write-Host "`n      $link`n" -ForegroundColor White
Good 'Link đã được copy sẵn, chỉ cần dán (Ctrl+V) để gửi.'
try { [Net.Dns]::GetHostAddresses($name) | Out-Null } catch {
    Bad "Mạng của máy này chưa tìm ra link. Trên máy này hãy dùng $Local ; người khác vẫn mở link được."
}
Write-Host "`n  Web chạy ngầm: đóng cửa sổ này vẫn được. Đừng để máy ngủ."
Write-Host '  Muốn tắt web: bấm đúp tat-web.bat. Chạy lại chay-web.bat sẽ tạo link mới.'
