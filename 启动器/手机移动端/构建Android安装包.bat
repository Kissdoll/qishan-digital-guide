@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0..\..\android" || exit /b 1
call gradlew.bat :app:assembleDebug :app:lintDebug
if errorlevel 1 (
    echo 构建失败，请查看上面的错误信息。
    pause
    exit /b 1
)
copy /y "app\build\outputs\apk\debug\app-debug.apk" "..\AI数字导游-Android-调试版.apk"
if errorlevel 1 (
    echo 安装包复制失败。
    pause
    exit /b 1
)
echo 安装包已生成到项目主目录。
pause
