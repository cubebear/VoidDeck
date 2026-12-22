@echo off
chcp 65001 >nul
rem 隐私自检，默认只输出状态
cd /d "%~dp0.."
docker compose exec -T -u root desktop bash -s < desktop\root\usr\local\bin\box-check
pause
