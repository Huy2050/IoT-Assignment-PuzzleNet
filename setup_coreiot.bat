@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [LOI] Chua co moi truong ao .venv. Vui long chay setup.bat truoc!
    pause
    exit /b 1
)

".venv\Scripts\python.exe" "coreiot\setup\provision_coreiot.py"
echo.
pause
