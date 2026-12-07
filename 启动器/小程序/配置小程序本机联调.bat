@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0..\.." || exit /b 1
if not defined SADTALKER_PORT set "SADTALKER_PORT=7861"
set "PYTHONIOENCODING=utf-8"
"D:\kissdoll\Anaconda3\envs\sadtalker\python.exe" "tools\enable_miniprogram_live.py" --api-base "http://127.0.0.1:%SADTALKER_PORT%/mini-api"
if errorlevel 1 (
    pause
    exit /b 1
)
echo 请启动「启动器 - 电脑网页端 - 启动数字导游」，再在微信开发者工具重新编译。
pause
