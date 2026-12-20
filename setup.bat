@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo ============================================================
echo   PUZZLENET GATEWAY - SETUP MOI TRUONG (WINDOWS)
echo ============================================================

where python >nul 2>&1
if errorlevel 1 (
    echo [LOI] Khong tim thay Python trong PATH. Vui long cai Python 3.10+.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Dang tao virtual environment (.venv)...
    python -m venv .venv
    if errorlevel 1 (
        echo [LOI] Khong tao duoc .venv.
        pause
        exit /b 1
    )
) else (
    echo [1/3] Da co san .venv, bo qua buoc tao moi.
)

echo [2/3] Dang cai dat thu vien tu requirements.txt...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\pip.exe" install -r requirements.txt
if errorlevel 1 (
    echo [LOI] Cai dat thu vien that bai. Kiem tra ket noi mang.
    pause
    exit /b 1
)

echo [3/3] Kiem tra file cau hinh .env...
if not exist ".env" (
    copy ".env.example" ".env" >nul
    echo Da tao file .env tu .env.example.
    echo Hay mo file .env va dien COREIOT_HOST + COREIOT_ACCESS_TOKEN truoc khi chay start.bat.
) else (
    echo Da co san file .env (giu nguyen cau hinh hien tai).
)

echo.
echo [XONG] Cai dat thanh cong!
echo Buoc tiep theo:
echo   1. Mo file .env dien cong COM cua Hop B va cau hinh CoreIOT.
echo   2. Xem README.md: LIVE can chay Gateway Core truoc, sau do start.bat.
echo ============================================================
pause
