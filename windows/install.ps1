param([switch]$Check, [switch]$NoBrowser, [switch]$Repair)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
function Find-Python {
    foreach ($name in 'python.exe','python3.exe','py.exe') {
        foreach ($app in @(Get-Command $name -CommandType Application -All -ErrorAction SilentlyContinue)) {
            if ($app.Source -like '*\Microsoft\WindowsApps\python*.exe') { continue }
            $prefix = @()
            if ($name -eq 'py.exe') { $prefix = @('-3') }
            $exe = $app.Source
            $path = & $exe @prefix -I -B -c 'import sys; print(sys.executable) if sys.version_info >= (3,9) else sys.exit(1)' 2>$null
            if ($LASTEXITCODE -eq 0 -and $path) { return $path }
        }
    }
}
$env:PYLAUNCHER_ALLOW_INSTALL = $null
$env:PYTHON_MANAGER_AUTOMATIC_INSTALL = 'false'
$python = Find-Python
if (-not $python) {
    Write-Host '未找到 Python 3.9+。'
    foreach ($name in 'winget.exe','docker.exe','wsl.exe','curl.exe') {
        if (-not (Get-Command $name -ErrorAction SilentlyContinue)) { Write-Host "未发现 $name" }
    }
    if ($Check) { exit 1 }
    if (-not (Get-Command winget.exe -ErrorAction SilentlyContinue)) { throw '请先安装或更新 Microsoft 应用安装程序 (WinGet)，再重新运行。' }
    if ([Console]::IsInputRedirected) { throw '请在交互终端中运行向导。' }
    $answer = Read-Host '是否从 WinGet 安装 Python.Python.3.13？可能需要管理员授权 [y/N]'
    if ($answer -notmatch '^(y|yes)$') { exit 1 }
    & winget.exe install --id Python.Python.3.13 --exact --source winget --no-upgrade --interactive
    if ($LASTEXITCODE -ne 0) { throw 'Python 安装未完成，请按上方提示处理后重新运行。' }
    $env:Path += ';' + [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')
    $python = Find-Python
    if (-not $python) { throw '请重新打开终端并运行向导，确认 Python 3.9+ 已加入 PATH。' }
}
$options = @()
if ($Check) { $options += '--check' }
if ($NoBrowser) { $options += '--no-browser' }
$target = if ($Repair) { 'tools/repair.py' } else { 'tools/install.py' }
& $python -I -B -u $target @options
exit $LASTEXITCODE
