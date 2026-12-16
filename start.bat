@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [LOI] Chua co .venv. Vui long chay setup.bat truoc!
    pause
    exit /b 1
)

if not exist ".env" (
    echo [CANH BAO] Chua co file .env, dang sao chep tam tu .env.example...
    copy ".env.example" ".env" >nul
)

echo Dang khoi dong PuzzleNet PC Gateway (T08 + T10 + N06)...
".venv\Scripts\python.exe" -m gateway.run_all
if errorlevel 1 (
    echo.
    echo [LOI] Gateway dung bat thuong. Kiem tra log phia tren.
    pause
)
