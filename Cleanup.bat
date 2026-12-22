@echo off
call "%~dp0windows\cleanup.bat" %*
exit /b %errorlevel%
