@echo off
REM UTF-8 BOM付きで保存すること

echo ============================================================
echo    ColPali Search System - Server Start
echo ============================================================
echo.

REM Change to batch file directory
cd /d "%~dp0"

REM Check virtual environment
if not exist "venv\Scripts\activate.bat" (
    echo ERROR: Virtual environment not found
    echo.
    echo Please create virtual environment first:
    echo    python -m venv venv
    echo    .\venv\Scripts\activate.bat
    echo    pip install -r requirements.txt
    echo.
    pause
    exit /b 1
)

echo [1/3] Activating virtual environment...
call venv\Scripts\activate.bat

echo [2/3] Checking Python environment...
python --version
echo.

echo [3/3] Starting server...
echo.
echo ============================================================
echo Server is running
echo ============================================================
echo.
echo Open these URLs in your browser:
echo    Main page: http://localhost:8000
echo    Settings:  http://localhost:8000/settings.html
echo    History:   http://localhost:8000/history.html
echo.
echo Press Ctrl+C to stop the server
echo ============================================================
echo.

REM Start server
uvicorn app:app --host 0.0.0.0 --port 8000 --reload

pause
