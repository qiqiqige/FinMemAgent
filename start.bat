@echo off
echo Starting FinMemAgent...
echo.

REM Check if DASHSCOPE_API_KEY is set
if "%DASHSCOPE_API_KEY%"=="" (
    echo WARNING: DASHSCOPE_API_KEY environment variable is not set.
    echo Please set it before starting: set DASHSCOPE_API_KEY=your-key
    echo.
)

REM Install dependencies if needed
pip install -r requirements.txt -q 2>nul

REM Start the backend server
echo Starting backend on http://localhost:8080
python -m uvicorn backend.app:app --host 0.0.0.0 --port 8080 --reload

pause
