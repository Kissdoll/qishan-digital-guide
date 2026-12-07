@echo off
chcp 65001 >nul
setlocal
if not defined SADTALKER_PORT set "SADTALKER_PORT=7861"
set "ADB=%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe"
if not exist "%ADB%" (
    echo 未找到 Android SDK 的 adb.exe，请先安装 Android Studio 的 Platform-Tools。
    pause
    exit /b 1
)
echo 请先打开「启动器 - 电脑网页端」中的「启动数字导游」或「启动多端联调」。
echo 开启手机 USB 调试，用数据线连接电脑并允许调试。
"%ADB%" -d wait-for-device
if errorlevel 1 goto failed
"%ADB%" -d reverse tcp:%SADTALKER_PORT% tcp:%SADTALKER_PORT%
if errorlevel 1 goto failed
echo.
echo 在手机浏览器打开 http://127.0.0.1:%SADTALKER_PORT%
echo 保持 USB 连接和电脑后台运行。手机浏览器可以在这个地址申请麦克风权限。
pause
exit /b 0

:failed
echo USB 转发失败。请检查数据线和调试授权，并确认只连接一部真机。
pause
exit /b 1
