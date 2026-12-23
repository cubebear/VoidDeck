@echo off
setlocal
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File ".\windows\install.ps1" -Repair %*
set "rc=%errorlevel%"
popd
if "%~1"=="" pause
exit /b %rc%
