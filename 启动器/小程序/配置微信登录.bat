@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0..\.." || exit /b 1
"D:\kissdoll\Anaconda3\envs\sadtalker\python.exe" "tools\configure_miniprogram_wechat.py"
echo.
pause
