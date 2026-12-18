@echo off
cd /d "%~dp0"
echo Starting Arize Phoenix (Observability ^& Evals UI)...
echo Open: http://127.0.0.1:6006
echo.
if exist ".venv\Scripts\python.exe" (
    start "" cmd /c "timeout /t 4 /nobreak >nul && start http://127.0.0.1:6006"
    ".venv\Scripts\python.exe" -m phoenix.server.main serve
) else (
    echo [ERROR] .venv not found. Run: python -m venv .venv ^&^& .venv\Scripts\python.exe -m pip install -r requirements.txt
    pause
)
