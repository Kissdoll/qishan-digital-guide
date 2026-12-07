@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0..\.." || exit /b 1
set "GUIDE_ANDROID_ENABLED=1"
set KMP_DUPLICATE_LIB_OK=TRUE
set PYTHONIOENCODING=utf-8
if not defined SADTALKER_PORT set SADTALKER_PORT=7861

echo ================================================
echo    Qi Shan Wan Fo Si  -  AI Digital Guide
echo    Port: %SADTALKER_PORT%
echo ================================================
echo.

netstat -ano | findstr ":%SADTALKER_PORT%" | findstr LISTENING >nul
if not errorlevel 1 (
    echo [ERROR] Port %SADTALKER_PORT% is already in use.
    echo.
    echo   Option 1: close the other instance of this app
    echo   Option 2: use a different port - open this .bat in Notepad,
    echo             change the line   set SADTALKER_PORT=7861
    echo             to a free port such as 7862, then save and run again
    echo.
    pause
    exit /b 1
)

echo Starting... first launch takes about 10 seconds to load models.
echo Open your browser at:  http://127.0.0.1:%SADTALKER_PORT%
echo.

"D:\kissdoll\Anaconda3\envs\sadtalker\python.exe" app_sadtalker.py

echo.
echo [App exited]  errorlevel=%ERRORLEVEL%
echo If there is a red error above, copy it when asking for help.
pause
