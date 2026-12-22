@echo off
rem 双击修改用户数据目录，改完会自动重启 VoidDeck
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0voiddeck.ps1" -Action config
if errorlevel 1 pause
