@echo off
cd /d "%~dp0"
echo Starting ePerolehan ADK Account Creation Agent...
start "" cmd /c "timeout /t 3 /nobreak >nul && start http://127.0.0.1:8000/dev-ui/?app=account_creation_agent"
".venv\Scripts\python.exe" run_adk_ui.py
pause
