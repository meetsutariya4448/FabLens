@echo off
REM FabLens one-click launcher for Windows (start.py picks Python 3.11/3.12 itself)
cd /d "%~dp0"
where python >nul 2>nul && (python start.py %*) || (py start.py %*)
pause
