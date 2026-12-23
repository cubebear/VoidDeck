# VoidDeck Windows 控制脚本（由 start.bat / config.bat 调用）
#   -Action start  ：启动（第一次运行、或保存的目录在这台电脑上不存在时询问目录）
#   -Action config ：重新设置目录，然后重启
#   -Action backup/rebuild/rollback/verify 使用同一套跨平台维护脚本
param(
    [ValidateSet('start','config','backup','rebuild','rollback','verify','restore','check-update','upgrade','auto-check','cleanup','auto-cleanup','auto-diagnose','repair','doctor','stop','status','logs','proxy')][string]$Action = 'start',
    [string]$Proxy = $env:VOIDDECK_PROXY,
    [string]$BuildProxy = $env:VOIDDECK_BUILD_PROXY,
    [string]$DesktopPort = $env:VOIDDECK_PORT,
    [string]$Scale = $env:VOIDDECK_SCALE,
    [switch]$Check,
    [string]$Snapshot,
    [string]$Parts,
    [string]$Keep,
    [switch]$List,
    [switch]$IncludeShares,
    [switch]$NoUpdateCheck,
    [switch]$NoDiagnose,
    [ValidateSet('on','off','status','setup')][string]$Mode = 'status',
    [switch]$NoBrowser
)

$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$Root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $Root
$EnvFile = Join-Path $Root '.env'
if ($Action -eq 'repair') {
    & (Join-Path $PSScriptRoot 'install.ps1') -Repair -Check:$Check
    exit $LASTEXITCODE
}
$ContextFile = Join-Path $Root '.docker-context'
if (-not $env:DOCKER_CONTEXT -and -not $env:DOCKER_HOST -and (Test-Path -LiteralPath $ContextFile -PathType Leaf)) {
    $contextName = (Get-Content -LiteralPath $ContextFile -Encoding UTF8 -Raw).Trim()
    if ($contextName -notmatch '^[a-zA-Z0-9][a-zA-Z0-9_.-]*$') { Write-Error 'Docker 上下文无效。'; exit 1 }
    $env:DOCKER_CONTEXT = $contextName
}

function Fail($msg) {
    Write-Host ""
    Write-Host "✗ $msg" -ForegroundColor Red
    if ($Action -eq 'start' -and (Test-Path -LiteralPath $EnvFile)) {
        Invoke-StartupDiagnosis
        Write-Host '请核对上方提示，处理后重新启动。'
    }
    exit 1
}

# ---------- .env 读写（保持 UTF-8 无 BOM、LF 换行，docker compose 才能正确读取）----------
function Get-EnvLines { return @(Get-Content -LiteralPath $EnvFile -Encoding UTF8) }

function Get-EnvValue([string]$Key) {
    $line = Get-EnvLines | Where-Object { $_ -match "^$Key=" } | Select-Object -Last 1
    if ($null -eq $line) { return $null }          # 没有配置过
    return $line.Substring($Key.Length + 1)        # 可能是空字符串
}

function Set-EnvValue([string]$Key, [string]$Value) {
    $lines = [System.Collections.Generic.List[string]]::new()
    foreach ($l in Get-EnvLines) { $lines.Add($l) }
    $done = $false
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if (-not $done -and $lines[$i] -match "^#?$Key=") { $lines[$i] = "$Key=$Value"; $done = $true }
    }
    if (-not $done) { $lines.Add("$Key=$Value") }
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [IO.File]::WriteAllText($EnvFile, (($lines -join "`n") + "`n"), $utf8NoBom)
}

# ---------- 目录询问 ----------
function Clean-Path([string]$p) {
    $p = $p.Trim().Trim('"').Trim("'").Trim()
    $p = $p -replace '\\', '/'
    if ($p.Length -gt 3) { $p = $p.TrimEnd('/') }
    return $p
}

function Ask-Dir([string]$Key, [string]$Desc, [string]$Default, [bool]$AllowEmpty, [bool]$Force, [string[]]$Note = @()) {
    $cur = Get-EnvValue $Key
    $curExists = ($cur) -and (Test-Path -LiteralPath $cur -PathType Container)
    $curIsInternal = ($null -ne $cur) -and ($cur -eq '') -and $AllowEmpty

    if (-not $Force) {
        if ($curExists -or $curIsInternal) { return }
    }

    $keep = $Default
    if ($curExists) { $keep = $cur }
    elseif ($curIsInternal) { $keep = '-' }

    # 需要提问时才显示说明（已经设置过就直接返回，不打印）
    foreach ($line in $Note) { Write-Host "  $line" -ForegroundColor DarkGray }
    while ($true) {
        Write-Host ""
        Write-Host "【$Desc】" -ForegroundColor Cyan
        if ($keep -eq '-') { Write-Host "  直接回车使用：Docker 内部存储" } else { Write-Host "  直接回车使用：$keep" }
        if ($AllowEmpty) { Write-Host "  输入 - 表示不放在真机，存在 Docker 内部存储里" }
        Write-Host "  也可以把文件夹直接拖进这个窗口"
        $ans = Clean-Path (Read-Host "  请输入目录路径")
        if ($ans -eq '') { $ans = $keep }

        if ($ans -eq '-' -and $AllowEmpty) {
            Set-EnvValue $Key ''
            Write-Host "  已设置：Docker 内部存储" -ForegroundColor Green
            return
        }
        if ($ans -notmatch '^[A-Za-z]:/.+') {
            Write-Host "  ✗ 请输入完整路径，例如 D:/voiddeck/data（不能直接用盘符根目录）" -ForegroundColor Yellow
            continue
        }
        $user = $env:USERNAME
        $profileDir = ($env:USERPROFILE -replace '\\', '/')
        if (($ans -like "$profileDir*") -or ($user -and $ans -match "/$([regex]::Escape($user))(/|$)")) {
            Write-Host "  ⚠ 这个路径里含有本机用户名（$user），容器里能看到挂载路径，用户名会因此暴露。" -ForegroundColor Yellow
            $yn = Read-Host "  仍然使用？(y/N)"
            if ($yn -notmatch '^[yY]') { continue }
        }
        try {
            New-Item -ItemType Directory -Force -Path $ans -ErrorAction Stop | Out-Null
        } catch {
            Write-Host "  ✗ 无法创建这个目录，请换一个" -ForegroundColor Yellow
            continue
        }
        Set-EnvValue $Key $ans
        Write-Host "  已设置：$ans" -ForegroundColor Green
        return
    }
}

function Setup-Dirs([bool]$Force) {
    $note = @(
        '说明：Windows 上把用户数据放在真机文件夹，可能出现 SSH 私钥权限报错、Chrome 偶尔变慢；',
        '      放在 Docker 内部存储最稳定（会占用 Docker 虚拟磁盘 1-2 GB）。'
    )
    Ask-Dir 'DATA_DIR' '用户数据目录（Chrome 资料、Claude 登录状态，里面有登录凭证）' '-' $true $Force $note
}

# 浏览器会沿用上次保存的窗口大小，--start-maximized 只在第一次生效，所以打开后自己把窗口最大化。
# 要在页面连上桌面之前就最大化：连上之后再改大小，桌面背景有时不会重画新出来的区域（留黑边）。
# 只认 Chrome / Edge 进程里新出现的可见窗口，不会动到别的程序
function Add-GcWin {
    if ('GcWin' -as [type]) { return }
    Add-Type -TypeDefinition @"
using System; using System.Text; using System.Collections.Generic; using System.Runtime.InteropServices;
public static class GcWin {
    delegate bool EnumProc(IntPtr h, IntPtr l);
    [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc f, IntPtr l);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] static extern int GetWindowTextLength(IntPtr h);
    [DllImport("user32.dll")] static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int n);
    public static IntPtr[] List(uint[] pids) {
        var r = new List<IntPtr>();
        EnumWindows((h, l) => {
            if (!IsWindowVisible(h) || GetWindowTextLength(h) == 0) return true;
            uint pid; GetWindowThreadProcessId(h, out pid);
            if (Array.IndexOf(pids, pid) >= 0) r.Add(h);
            return true;
        }, IntPtr.Zero);
        return r.ToArray();
    }
    public static string Title(IntPtr h) { var sb = new StringBuilder(256); GetWindowText(h, sb, 256); return sb.ToString(); }
}
"@
}

function Get-BrowserWindows {
    $pids = [uint32[]]@(Get-Process chrome, msedge -ErrorAction SilentlyContinue | ForEach-Object { $_.Id })
    return @([GcWin]::List($pids))
}

function Open-AppWindow([string]$Browser, [string]$Url, [string]$Title) {
    $before = @()
    try { Add-GcWin; $before = Get-BrowserWindows } catch { }
    Start-Process -FilePath $Browser -ArgumentList "--app=$Url", '--start-maximized'
    try {
        # 每 0.1 秒找一次新窗口；10 秒后还没找到，就按页面标题找（新数据卷第一次启动时标题最多要等 60 秒）
        for ($i = 0; $i -lt 600; $i++) {
            $wins = Get-BrowserWindows
            $hit = $wins | Where-Object { $before -notcontains $_ } | Select-Object -First 1
            if (-not $hit -and $i -ge 100) { $hit = $wins | Where-Object { [GcWin]::Title($_) -eq $Title } | Select-Object -First 1 }
            if ($hit) { [void][GcWin]::ShowWindow($hit, 3); return }
            Start-Sleep -Milliseconds 100
        }
    } catch { }
}

# Chrome 优先，其次 Edge（Windows 10/11 自带）；都没有时返回空
function Get-Browser {
    return @(
        (Join-Path $env:ProgramFiles 'Google\Chrome\Application\chrome.exe'),
        (Join-Path ${env:ProgramFiles(x86)} 'Google\Chrome\Application\chrome.exe'),
        (Join-Path $env:LOCALAPPDATA 'Google\Chrome\Application\chrome.exe'),
        (Join-Path ${env:ProgramFiles(x86)} 'Microsoft\Edge\Application\msedge.exe'),
        (Join-Path $env:ProgramFiles 'Microsoft\Edge\Application\msedge.exe')
    ) | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -First 1
}

# 和 Mac 版一样用独立的应用窗口打开，并且最大化（桌面分辨率跟着窗口走）：优先 Chrome，其次 Edge（Windows 10/11 自带），都没有时用默认浏览器
function Open-Desktop([string]$url) {
    $browser = Get-Browser
    if ($browser) {
        $title = Get-EnvValue 'UI_TITLE'; if (-not $title) { $title = 'Desktop' }
        Open-AppWindow $browser $url $title
    } else { Start-Process $url }
}

function Ensure-Docker {
    docker info *> $null
    if ($LASTEXITCODE -eq 0) { return }
    Write-Host "正在启动 Docker Desktop..."
    $exe = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
    if (Test-Path $exe) { Start-Process $exe }
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Seconds 2
        docker info *> $null
        if ($LASTEXITCODE -eq 0) { return }
    }
    Fail "Docker 没有启动成功，请手动打开 Docker Desktop 后重试"
}

# 每台安装独立的主机名和数据卷名：缺失或还是旧版本固定默认值时生成，之后保持不变
function Ensure-Identity {
    $h = Get-EnvValue 'BOX_HOSTNAME'
    if (-not $h -or $h -eq 'debian-desktop') {
        $names = 'alex amy andrew anna ben beth brian carlos chris claire daniel david diana emily emma eric ethan grace hannah henry isaac jack james jason jenny jessica john jordan josh julia kate kevin kyle laura leo linda lucas luke maria mark matt maya megan michael mike nate nick nina noah olivia omar paul peter rachel ryan sam sara sean sophia steve tom tony tyler victor will zoe' -split ' '
        $suf = 'desktop desktop desktop pc pc workstation linux debian dev home office tower' -split ' '
        $h = (Get-Random -InputObject $names) + '-' + (Get-Random -InputObject $suf)
        Set-EnvValue 'BOX_HOSTNAME' $h
        Write-Host "已生成主机名：$h"
    }
    $vol = Get-EnvValue 'DATA_VOLUME'
    if (-not $vol) {
        $vol = 'voiddeck_config'
        Set-EnvValue 'DATA_VOLUME' $vol
    }
    docker volume create $vol *> $null
    if ($LASTEXITCODE -ne 0) { Fail "无法创建实例数据卷" }
}

# ---------- 启动 ----------
function Invoke-StartupDiagnosis {
    if ($Action -ne 'start' -or $NoDiagnose -or $env:VOIDDECK_AUTO_DIAGNOSE -eq '0' -or
        [Console]::IsInputRedirected -or [Console]::IsOutputRedirected -or
        (Test-Path -LiteralPath (Join-Path $Root '.auto-diagnose-disabled'))) { return }
    try {
        $scriptPath = Join-Path $Root 'tools/startup_diagnosis.py'
        if (-not (Test-Path -LiteralPath $scriptPath -PathType Leaf)) { return }
        $py = Get-Command py.exe -ErrorAction SilentlyContinue
        if ($py) { & $py.Source -3 -B -u $scriptPath start default }
        else {
            $python = Get-Command python.exe -ErrorAction SilentlyContinue
            if (-not $python -or $python.Source -like '*\Microsoft\WindowsApps\*') { return }
            & $python.Source -B -u $scriptPath start default
        }
        if ($LASTEXITCODE -ne 0) { Write-Warning '本次跳过启动诊断。' }
    } catch { Write-Warning '本次跳过启动诊断。' }
}

function Invoke-StartupUpdate {
    if ($Action -ne 'start' -or $NoUpdateCheck -or $env:VOIDDECK_AUTO_CHECK -eq '0' -or
        [Console]::IsInputRedirected -or [Console]::IsOutputRedirected -or
        (Test-Path -LiteralPath (Join-Path $Root '.auto-check-disabled'))) { return }
    $cli = @('-B', '-u', (Join-Path $Root 'tools/maintenance.py'), 'startup-update', 'default')
    try {
        $py = Get-Command py.exe -ErrorAction SilentlyContinue
        if ($py) { & $py.Source -3 @cli }
        else {
            $python = Get-Command python.exe -ErrorAction SilentlyContinue
            if (-not $python -or $python.Source -like '*\Microsoft\WindowsApps\*') { return }
            & $python.Source @cli
        }
        if ($LASTEXITCODE -ne 0) { Write-Warning "更新操作未完成，请查看提示，必要时运行 Start.bat doctor。" }
    } catch { Write-Warning "本次跳过更新检查。" }
}

function Start-Box {
    Setup-Dirs $false
    $d = Get-EnvValue 'DATA_DIR'
    Write-Host ""
    if ($d) { Write-Host "数据目录：$d" } else { Write-Host "数据目录：（Docker 内部存储）" }

    Ensure-Identity
    Test-Configuration
    # 优先使用已有镜像，桌面打开后再检查更新。
    $img = Get-EnvValue 'DESKTOP_IMAGE'; if (-not $img) { $img = 'voiddeck-desktop:latest' }
    docker image inspect $img *> $null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "第一次运行要下载并构建桌面镜像（约 6 GB），通常需要 10–30 分钟，请不要关闭这个窗口。" -ForegroundColor Yellow
        docker compose build
        if ($LASTEXITCODE -ne 0) { Fail "镜像构建失败，请根据上面的报错排查，或附上这段输出到项目 Issue 反馈" }
    }

    # Docker 虚拟机里有 DMI 硬件信息时，启用伪造覆盖层
    $override = Join-Path $Root 'compose.override.yaml'
    $dmi = Join-Path $Root 'compose.dmi.yaml'
    $owned = (Test-Path -LiteralPath $override) -and ((Get-FileHash -LiteralPath $override).Hash -eq (Get-FileHash -LiteralPath $dmi).Hash)
    docker run --rm --network none --entrypoint test $img -d /sys/devices/virtual/dmi/id *> $null
    if ($LASTEXITCODE -eq 0) {
        if (-not (Test-Path -LiteralPath $override)) { Copy-Item -LiteralPath $dmi -Destination $override -ErrorAction Stop }
        elseif (-not $owned) { Write-Warning "已保留自定义 compose.override.yaml，请自行确认 DMI 挂载。" }
    } elseif ($LASTEXITCODE -eq 1 -and $owned) {
        Remove-Item -LiteralPath $override
    } elseif ($LASTEXITCODE -ne 1) { Fail "无法检查桌面镜像中的 DMI 目录" }

    docker compose up -d --no-build
    if ($LASTEXITCODE -ne 0) { Fail "启动失败，请根据上面的报错排查，或附上这段输出到项目 Issue 反馈" }

    $port = Get-EnvValue 'DESKTOP_PORT'; if (-not $port) { $port = '3080' }
    $url = "http://127.0.0.1:$port"
    Write-Host "等待桌面就绪..."
    $ready = $false
    $t0 = Get-Date; $told = $false
    while (((Get-Date) - $t0).TotalMinutes -lt 5) {
        try {
            $page = Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 $url
            if ($page.Content.Contains('/*dpr*/')) { $ready = $true; break }
        } catch { }
        Start-Sleep -Seconds 2
        if (-not $told -and ((Get-Date) - $t0).TotalSeconds -gt 30) {
            Write-Host "（新数据卷第一次启动时，要在桌面里装好 Claude Code，网络慢时需要几分钟）" -ForegroundColor DarkGray
            $told = $true
        }
    }
    if (-not $ready) { Fail "桌面未就绪，请检查代理和 docker compose logs --tail 80" }
    if (-not $NoBrowser -and $env:NO_BROWSER -ne "1") { Open-Desktop $url }
    Write-Host "VoidDeck 已启动：$url（建议用 Chrome 或 Edge 打开，剪贴板才能双向使用）" -ForegroundColor Green
    Invoke-StartupDiagnosis
    Invoke-StartupUpdate
    Write-Host "首次使用请先在桌面内打开 Chrome 或 Chromium，等待扩展下载。运行 Start.bat doctor 检查应用与网络。"
    if (-not $NoBrowser) { Start-Sleep -Seconds 2 }
}

# 从 Windows 这一侧试一次代理：本机代理用 127.0.0.1，局域网代理用填写的地址
function Test-Proxy([string]$ProxyHost, [int]$Port) {
    $h = $ProxyHost
    if ($h -eq 'host.docker.internal') { $h = '127.0.0.1' }
    $curl = Join-Path $env:SystemRoot 'System32\curl.exe'
    if (Test-Path -LiteralPath $curl) {
        foreach ($url in 'https://www.gstatic.com/generate_204','https://www.google.com/generate_204') {
            $code = & $curl -s -o NUL -m 8 -w '%{http_code}' --noproxy 'invalid.local' --socks5-hostname "${h}:$Port" $url 2>$null
            if ($code -eq '204') { return $true }
        }
        return $false
    }
    $c = New-Object Net.Sockets.TcpClient
    try { return ($c.ConnectAsync($h, $Port).Wait(3000) -and $c.Connected) } catch { return $false } finally { $c.Close() }
}

function Test-Configuration {
    docker compose config --quiet
    if ($LASTEXITCODE -ne 0) { Fail "Compose 配置无效，请检查 .env 和 Compose 版本。" }
    if (-not (Test-Path -LiteralPath $SingBox -PathType Leaf)) { Fail "缺少代理配置，请重新运行 Start.bat。" }
    Get-Content -Raw -LiteralPath $SingBox -Encoding UTF8 | docker run --rm -i --network none ghcr.io/sagernet/sing-box:latest check -c stdin
    if ($LASTEXITCODE -ne 0) { Fail "代理配置无效，请检查 proxy/sing-box.json。" }
}

function Invoke-Diagnostics([string]$Mode) {
    # Windows PowerShell defaults to ASCII and may append CRLF to native stdin.
    $OutputEncoding = New-Object Text.UTF8Encoding($false)
    $scriptText = [IO.File]::ReadAllText((Join-Path $Root 'tools/diagnose.sh'), [Text.Encoding]::UTF8)
    if (-not $scriptText) { Fail "缺少 tools/diagnose.sh，请重新解压完整部署包。" }
    $scriptText = $scriptText.Replace("`r", "") + "`n"
    if ($Mode -eq 'engine') {
        $resources = docker info --format '{{.NCPU}}/{{.MemTotal}}' 2>$null
        if (-not $resources) { $resources = 'unknown' }
        $scriptText | docker run --rm -i --network none --device /dev/net/tun --cap-add NET_ADMIN --entrypoint sh ghcr.io/sagernet/sing-box:latest -s -- engine $resources
        if ($LASTEXITCODE -ne 0) { Fail "请检查 ghcr.io 镜像下载、Linux 容器模式、TUN 和 NET_ADMIN 支持。" }
    } else {
        $scriptText | docker compose exec -T desktop sh -s -- desktop
        if ($LASTEXITCODE -ne 0) { Fail "桌面检查未通过。请检查上游代理和 Start.bat logs。刚切换网络时等 1–2 分钟再试。" }
    }
}

function Test-FreePort([int]$Number) {
    $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $Number)
    try { $listener.Start(); return $true } catch { return $false } finally { $listener.Stop() }
}

if ($Action -eq 'auto-diagnose') {
    if ($Mode -eq 'setup') { Fail '请选择 on、off 或 status。' }
    $cli = @('-B', (Join-Path $Root 'tools/startup_diagnosis.py'), $Mode.ToLowerInvariant())
    if (Get-Command py.exe -ErrorAction SilentlyContinue) { & py.exe -3 @cli }
    elseif (Get-Command python.exe -ErrorAction SilentlyContinue) { & python.exe @cli }
    else { Fail '管理自动诊断需要 Python 3.9 或更新版本。' }
    exit $LASTEXITCODE
}

if ($Action -in 'backup','rebuild','rollback','verify','restore','check-update','upgrade','auto-check','cleanup','auto-cleanup') {
    $cli = @('-u', (Join-Path $Root 'tools/maintenance.py'), $Action)
    if ($Action -in 'auto-check','auto-cleanup') { $cli += $Mode.ToLowerInvariant() }
    if ($Check) { $cli += '--check' }
    if ($PSBoundParameters.ContainsKey('Keep')) {
        if ($Keep -notmatch '^[1-9][0-9]{0,3}$') { Fail "保留数量应为 1–9999。" }
        $cli += @('--keep', $Keep)
    }
    if ($Parts) { $cli += @('--parts', $Parts) }
    if ($List) { $cli += '--list' }
    if ($IncludeShares) { $cli += '--include-shares' }
    if ($Snapshot) { $cli += @('--snapshot', $Snapshot) }
    if (Get-Command py.exe -ErrorAction SilentlyContinue) { & py.exe -3 @cli }
    elseif (Get-Command python.exe -ErrorAction SilentlyContinue) { & python.exe @cli }
    else { Fail "维护操作需要 Python 3.9 或更新版本。" }
    exit $LASTEXITCODE
}

if ($DesktopPort -and ($DesktopPort -notmatch '^[1-9][0-9]{0,4}$' -or [int]$DesktopPort -gt 65535)) { Fail "端口必须是 1–65535 的整数。" }
if ($Scale -and $Scale -notin '1','2') { Fail "缩放倍率只能为 1 或 2。" }
if ($BuildProxy -and $BuildProxy -ne 'direct' -and ($BuildProxy -notmatch '^[1-9][0-9]{0,4}$' -or [int]$BuildProxy -gt 65535)) { Fail "构建代理请填写端口号或 direct。" }
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { Fail "请先安装 Docker Desktop 并使用 Linux 容器。" }
docker compose version *> $null
if ($LASTEXITCODE -ne 0) { Fail "找不到 Compose 插件，请检查 Docker Desktop 安装。" }
Ensure-Docker
$platform = docker info --format '{{.OSType}}/{{.Architecture}}'
if ($LASTEXITCODE -ne 0 -or $platform -notmatch '^linux/(x86_64|amd64|aarch64|arm64)$') { Fail "请切换到 amd64 或 arm64 的 Linux 容器模式。" }
Write-Host "Docker 已连接  $platform"
$SingBox = Join-Path $Root 'proxy/sing-box.json'
if ($Action -in 'stop','logs','status','proxy' -and -not (Test-Path -LiteralPath $EnvFile)) { Fail "尚未配置，请先运行 Start.bat。" }
switch ($Action) {
    'stop' { docker compose stop; exit $LASTEXITCODE }
    'logs' { docker compose logs --tail 80; exit $LASTEXITCODE }
    'status' { docker compose ps -a; exit $LASTEXITCODE }
    'proxy' {
        $running = docker compose ps --status running --services
        if ($LASTEXITCODE -ne 0 -or $running) { Fail "请先保存工作并运行 Start.bat stop。" }
    }
}
Write-Host "正在检查网关镜像和 TUN 设备..."
Invoke-Diagnostics 'engine'
if ($Action -eq 'doctor') {
    if (-not (Test-Path -LiteralPath $EnvFile)) { Write-Host "环境检查通过。双击 Start.bat 初始化。"; exit 0 }
    Test-Configuration
    docker compose ps -a
    $services = docker compose ps --status running --services
    if ($LASTEXITCODE -ne 0) { Fail "无法读取容器状态。" }
    if ($services -contains 'desktop') {
        $number = Get-EnvValue 'DESKTOP_PORT'
        if (-not $number) { $number = 3080 }
        try {
            $page = Invoke-WebRequest -UseBasicParsing -TimeoutSec 4 "http://127.0.0.1:$number/"
            if (-not $page.Content.Contains('/*dpr*/')) { Fail "本机端口未返回桌面页面。" }
        } catch { Fail "桌面未就绪，请运行 Start.bat logs。" }
        Write-Host "本地桌面正常  http://127.0.0.1:$number/"
        Invoke-Diagnostics 'desktop'
    } elseif ($services) {
        Fail "只有部分服务运行，请检查 Start.bat logs。"
    } else { Write-Host "配置通过。桌面未运行，未测试外网。" }
    exit 0
}

if ($Action -eq 'start' -and (Test-Path -LiteralPath $EnvFile) -and -not (Test-Path -LiteralPath $SingBox -PathType Leaf)) {
    $existing = docker ps -aq --filter label=com.docker.compose.project=voiddeck
    if ($LASTEXITCODE -ne 0 -or $existing) { Fail '代理文件缺失，已保留原设置。请运行 Repair。' }
    docker volume inspect voiddeck_config *> $null
    if ($LASTEXITCODE -eq 0) { Fail '检测到原数据卷，拒绝重新生成代理。请核对备份。' }
}

# 首次使用（例如刚克隆开源仓库）：从 .example 模板生成本机配置，并询问上游代理
$Example = Join-Path $Root '.env.example'
if (-not (Test-Path -LiteralPath $EnvFile) -and (Test-Path -LiteralPath $Example)) {
    $existing = docker ps -aq --filter label=com.docker.compose.project=voiddeck
    docker volume inspect voiddeck_config *> $null
    if ($existing -or $LASTEXITCODE -eq 0) { Fail "已有 VoidDeck 容器或数据，请从原目录启动，避免误用已有数据。" }
    $number = 3080
    if ($DesktopPort) { $number = [int]$DesktopPort }
    while (-not (Test-FreePort $number)) {
        if ($DesktopPort -or $number -ge 3179) { Fail "无法绑定回环端口，请检查本机权限或用 -DesktopPort 指定空闲端口。" }
        $number++
    }
    Copy-Item -LiteralPath $Example -Destination $EnvFile -ErrorAction Stop
    Set-EnvValue 'DESKTOP_PORT' "$number"
    # 模板按 Mac Retina 屏默认 2 倍缩放；Windows 按系统显示缩放选：200% 及以上用 2，其余用 1
    $dpi = (Get-ItemProperty 'HKCU:\Control Panel\Desktop\WindowMetrics' -Name AppliedDPI -ErrorAction SilentlyContinue).AppliedDPI
    if (-not $dpi) { $dpi = 96 }
    if ($Scale) { Set-EnvValue 'BOX_SCALE' $Scale } elseif ($dpi -ge 192) { Set-EnvValue 'BOX_SCALE' '2' } else { Set-EnvValue 'BOX_SCALE' '1' }
}
$SingBox = Join-Path $Root 'proxy/sing-box.json'
$SingBoxExample = Join-Path $Root 'proxy/sing-box.json.example'
if ($Action -eq 'proxy' -or -not (Test-Path -LiteralPath $SingBox)) {
    if (-not (Test-Path -LiteralPath $SingBoxExample)) { Fail '缺少网关模板，请重新解压部署包。' }
    Write-Host ""
    Write-Host "【首次配置：上游代理】" -ForegroundColor Cyan
    Write-Host "  运行时使用 SOCKS5，默认同一端口也提供构建用的 HTTP 代理。可用 -BuildProxy 单独指定。"
    Write-Host "  代理软件装在这台电脑上：只填端口，例如 7890"
    Write-Host "  代理在局域网另一台电脑上：填 IP:端口，例如 192.168.1.10:7890（那台电脑的代理要开启「允许局域网连接」）"
    while ($true) {
        if ($Proxy) { $raw = $Proxy } else { $raw = Read-Host "  请输入代理（直接回车默认 7890）" }
        if ($null -eq $raw) { Fail "没有读到输入，请双击 windows\start.bat 运行" }
        $ans = $raw.Trim() -replace '^[A-Za-z0-9]+://', '' -replace '/+$', ''
        if ($ans -eq '') { $ans = '7890' }
        if ($ans -match '^([0-9]{1,5})$') { $proxyHost = 'host.docker.internal'; $port = [int]$Matches[1] }
        elseif ($ans -match '^([A-Za-z0-9.\-]+):([0-9]{1,5})$') { $proxyHost = $Matches[1]; $port = [int]$Matches[2] }
        elseif ($Proxy) { Fail "代理参数应为端口号或 IP:端口" }
        else { Write-Host "  ✗ 格式不对：只填端口（7890），或者填 IP:端口（192.168.1.10:7890）" -ForegroundColor Yellow; continue }
        if ($port -lt 1 -or $port -gt 65535) { if ($Proxy) { Fail "代理端口无效" }; Write-Host "  ✗ 端口要在 1 到 65535 之间" -ForegroundColor Yellow; continue }
        # 容器里的 127.0.0.1 是容器自己，本机代理要经 host.docker.internal 访问
        if ($proxyHost -in 'localhost', '127.0.0.1') { $proxyHost = 'host.docker.internal' }
        Write-Host "  正在测试代理..." -NoNewline
        if (Test-Proxy $proxyHost $port) { Write-Host " 可以连通" -ForegroundColor Green; break }
        Write-Host " 连不通" -ForegroundColor Yellow
        if ($Proxy) { Fail "SOCKS5 代理测试失败，请检查端口和网络。" }
        $yn = Read-Host "  请确认代理软件开着、端口没填错。直接回车重新填写，输入 y 仍然使用这个地址"
        if ($null -eq $yn) { Fail "没有读到输入，请双击 windows\start.bat 运行" }
        if ($yn -match '^[yY]') { break }
    }
    $source = $SingBoxExample
    if (Test-Path -LiteralPath $SingBox) { $source = $SingBox }
    $cfg = [IO.File]::ReadAllText($source) | ConvertFrom-Json -ErrorAction Stop
    $out = @($cfg.outbounds | Where-Object { $_.tag -eq 'upstream-proxy' })
    if ($out.Count -ne 1) { Fail "找不到唯一的 upstream-proxy 出站" }
    $out[0].server = $proxyHost
    $out[0].server_port = $port
    $json = $cfg | ConvertTo-Json -Depth 30
    [IO.File]::WriteAllText($SingBox, $json, (New-Object Text.UTF8Encoding($false)))
    $httpPort = $port
    if ($BuildProxy) { $httpPort = $BuildProxy }
    if ($BuildProxy -eq 'direct') { Set-EnvValue 'PROXY_URL' '' }
    else { Set-EnvValue 'PROXY_URL' "http://${proxyHost}:$httpPort" }
    if ($Action -eq 'proxy') { Write-Host '代理已更新，运行 Start.bat 启动。'; exit 0 }
    if ($proxyHost -eq 'host.docker.internal') { $shown = "本机端口 $port" } else { $shown = "${proxyHost}:$port" }
    Write-Host "  已写入上游代理：$shown" -ForegroundColor Green
}
if (-not (Test-Path -LiteralPath $EnvFile)) { Fail "找不到 .env 配置文件，也没有 .env.example 模板，请确认项目文件完整" }

if ($Action -eq 'config') {
    Setup-Dirs $true
    Write-Host ""
    Write-Host "提示：数据目录改了以后，之前的登录状态不会自动搬过去，需要重新登录（或者自己把旧目录里的文件拷过去）。"
    $yn = Read-Host "现在重启 VoidDeck 让新目录生效？(Y/n)"
    if ($yn -match '^[nN]') { exit 0 }
    docker compose down *> $null
}
Start-Box
