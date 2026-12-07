@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0.." || exit /b 1
if not defined SADTALKER_PORT set "SADTALKER_PORT=7861"
set "PYTHONIOENCODING=utf-8"
"D:\kissdoll\Anaconda3\envs\sadtalker\python.exe" "tools\start_android_lan.py" --with-web --port "%SADTALKER_PORT%"
set "RESULT=%ERRORLEVEL%"
echo.
pause
exit /b %RESULT%
