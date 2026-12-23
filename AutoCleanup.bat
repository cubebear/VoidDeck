@echo off
setlocal
call "%~dp0Start.bat" auto-cleanup -Mode setup
set "rc=%errorlevel%"
pause
exit /b %rc%
