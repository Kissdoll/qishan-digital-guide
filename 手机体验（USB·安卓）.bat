@echo off
setlocal
set ADB=C:\Users\Lenovo\AppData\Local\Android\Sdk\platform-tools\adb.exe
if not defined SADTALKER_PORT set SADTALKER_PORT=7861

if not exist "%ADB%" (
    echo [ERROR] adb.exe not found at:
    echo   %ADB%
    echo Install Android Studio, or edit the ADB line in this file.
    pause
    exit /b 1
)

echo ================================================
echo    Qi Shan Wan Fo Si  -  AI Digital Guide
echo    USB MODE for Android  -  port %SADTALKER_PORT%
echo ================================================
echo.
echo   This mode does NOT expose anything to the network.
echo   The phone talks to this PC over the USB cable only.
echo.
echo   Prepare the phone first:
echo     1. Settings - About phone - tap Build number 7 times
echo     2. Settings - Developer options - enable USB debugging
echo     3. Plug in the USB cable
echo     4. Accept the "Allow USB debugging?" prompt on the phone
echo.

"%ADB%" start-server >nul 2>&1
echo Devices currently attached:
"%ADB%" devices
echo.
echo Waiting for a phone ... plug it in if you have not yet.
"%ADB%" wait-for-device
echo Phone detected.
echo.

echo Setting up the port forward ...
"%ADB%" reverse --remove-all >nul 2>&1
"%ADB%" reverse tcp:%SADTALKER_PORT% tcp:%SADTALKER_PORT%
if errorlevel 1 (
    echo [ERROR] adb reverse failed - see the message above.
    pause
    exit /b 1
)

echo.
echo Active forwards:
"%ADB%" reverse --list
echo.
echo ================================================
echo   NOW OPEN THIS ON THE PHONE, in its browser:
echo.
echo       http://127.0.0.1:%SADTALKER_PORT%
echo ================================================
echo.
echo   That is the PHONE's own localhost, tunnelled over USB to
echo   this PC. Because it counts as localhost, the browser treats
echo   it as a secure origin, so the microphone works - you can use
echo   voice input, not just typing.
echo.
echo   Keep the cable plugged in while you test. The app itself must
echo   also be running - start it with the normal .bat in another window.
echo.
echo   To undo later:  "%ADB%" reverse --remove-all
echo.
pause
