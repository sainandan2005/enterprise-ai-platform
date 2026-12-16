@echo off
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0dev-up.ps1"
if errorlevel 1 (
    echo.
    echo dev-up failed. See the errors above.
    pause
)
endlocal
