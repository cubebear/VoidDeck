@echo off
setlocal
call "%~dp0..\Start.bat" verify %*
set "rc=%errorlevel%"
if "%~1"=="" pause
exit /b %rc%
