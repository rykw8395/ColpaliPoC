@echo off
REM UTF-8 BOM付きで保存すること

echo ============================================================
echo    ColPali Setup - Initial Installation
echo ============================================================
echo.
echo This script will:
echo   1. Create Python virtual environment
echo   2. Install dependencies
echo.
echo Setup will take 10-15 minutes
echo.
pause

REM Change to batch file directory
cd /d "%~dp0"

echo.
echo [1/4] Checking Python version...
python --version
if %ERRORLEVEL% neq 0 (
    echo.
    echo ERROR: Python not found
    echo.
    echo Please install Python 3.11 or higher from:
    echo    https://www.python.org/downloads/
    echo.
    echo Make sure to check "Add Python to PATH" during installation
    echo.
    pause
    exit /b 1
)

echo.
echo [2/4] Creating Python virtual environment...
if exist "venv" (
    echo Virtual environment already exists. Skipping...
) else (
    python -m venv venv
    if %ERRORLEVEL% neq 0 (
        echo ERROR: Failed to create virtual environment
        pause
        exit /b 1
    )
    echo Virtual environment created successfully
)

echo.
echo [3/4] Activating virtual environment...
call venv\Scripts\activate.bat

echo.
echo [4/4] Installing dependencies...
echo This will take 10-15 minutes. Please wait...
echo.

REM Upgrade pip
python -m pip install --upgrade pip --quiet

REM Install from requirements.txt
pip install -r requirements.txt

if %ERRORLEVEL% neq 0 (
    echo.
    echo ERROR: Failed to install packages
    echo.
    echo Please try:
    echo   1. Check internet connection
    echo   2. pip install -r requirements.txt --timeout 300
    echo   3. Run PowerShell as administrator
    echo.
    pause
    exit /b 1
)

echo.
echo ============================================================
echo Setup completed successfully!
echo ============================================================
echo.
echo Next steps:
echo   1. Double-click start_server.bat to start the server
echo   2. Open http://localhost:8000 in your browser
echo   3. Upload PDF/PowerPoint/Image files
echo   4. Start searching
echo.
echo LLM Setup (optional - for AI summary):
echo   1. Open http://localhost:8000/settings.html
echo   2. Register Google Gemini API key
echo      Get API key: https://aistudio.google.com/app/apikey
echo.
echo ============================================================
echo.
pause
