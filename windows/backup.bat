@echo off
setlocal
call "%~dp0..\Start.bat" backup %*
set "rc=%errorlevel%"
if "%~1"=="" pause
exit /b %rc%
