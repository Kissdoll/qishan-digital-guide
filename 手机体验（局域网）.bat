@echo off
cd /d "%~dp0"
set KMP_DUPLICATE_LIB_OK=TRUE
set PYTHONIOENCODING=utf-8
if not defined SADTALKER_PORT set SADTALKER_PORT=7861

rem Listen on ALL network cards so the phone can reach this PC.
rem The app default is 127.0.0.1 - that is why the phone cannot open it.
if not defined SADTALKER_HOST set SADTALKER_HOST=0.0.0.0

echo ================================================
echo    Qi Shan Wan Fo Si  -  AI Digital Guide
echo    PHONE MODE  -  listening on the whole LAN
echo    Port: %SADTALKER_PORT%
echo ================================================
echo.
echo   [WARN] In this mode anyone on the same network can
echo          open this page, and can read the uploaded /
echo          temp images that the app serves.
echo          Use it on YOUR OWN hotspot or home Wi-Fi.
echo          Do NOT run this on public / campus Wi-Fi.
echo.

netstat -ano | findstr ":%SADTALKER_PORT%" | findstr LISTENING >nul
if not errorlevel 1 (
    echo [ERROR] Port %SADTALKER_PORT% is already in use.
    echo.
    echo   The normal launcher is probably still running.
    echo   Close that window first, then run this file again.
    echo   Or use a different port - open this .bat in Notepad,
    echo   change the line   set SADTALKER_PORT=7861
    echo   to a free port such as 7862, then save and run again.
    echo.
    pause
    exit /b 1
)

echo Address to open on the PHONE - the phone must be on this Wi-Fi:
powershell -NoProfile -Command "Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } | ForEach-Object { '    http://' + $_.IPAddress + ':%SADTALKER_PORT%' }"
echo.
echo Notes:
echo   - The LAST address listed is usually the Wi-Fi one.
echo     The VMware ones, 192.168.75.x and 192.168.124.x, will NOT work.
echo   - Campus / public Wi-Fi often blocks phone-to-PC traffic.
echo     That is called client isolation. If nothing loads, turn on
echo     Windows Mobile Hotspot and join the phone to that instead.
echo.
echo Starting... first launch takes about 10 seconds.
echo.

"D:\kissdoll\Anaconda3\envs\sadtalker\python.exe" app_sadtalker.py

echo.
echo [App exited]  errorlevel=%ERRORLEVEL%
echo If there is a red error above, copy it when asking for help.
pause
